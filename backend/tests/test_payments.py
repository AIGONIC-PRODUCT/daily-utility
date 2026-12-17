import asyncio
import hashlib
import hmac
import json
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from fastapi import BackgroundTasks, HTTPException
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session
from starlette.requests import Request

from app.core.config import settings
from app.db.session import Base
from app.endpoint.v1.payments.router import (
    create_payment_order,
    create_payment_refund,
    confirm_cash_payment,
    razorpay_webhook,
    verify_payment,
)
from app.endpoint.v1.invoices.router import get_invoice
from app.models import Booking, Invoice, Notification, PaymentOrder, PaymentRefund, PaymentWebhookEvent, Service, User
from app.schemas import PaymentVerification, RefundCreate


class PaymentFlowTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine)
        self.original_settings = (
            settings.razorpay_key_id,
            settings.razorpay_key_secret,
            settings.razorpay_webhook_secret,
            settings.razorpay_live_payments_enabled,
        )
        settings.razorpay_key_id = "rzp_test_example"
        settings.razorpay_key_secret = "test-key-secret"
        settings.razorpay_webhook_secret = "test-webhook-secret"
        settings.razorpay_live_payments_enabled = False

        self.customer = User(
            id="customer-1",
            name="Test Customer",
            email="customer@example.test",
            mobile="+919876543210",
            role="customer",
            is_verified=True,
            is_active=True,
        )
        self.agency = User(
            id="agency-1",
            name="Test Agency",
            email="agency@example.test",
            mobile="+919876543211",
            role="agency",
            is_verified=True,
            is_active=True,
        )
        self.service = Service(
            id=1,
            name="Plumbing",
            category="Repairs",
            worker_category="Plumbing",
            base_price=399,
        )
        self.booking = Booking(
            id="booking-1",
            code="WC-TEST-1",
            customer_id=self.customer.id,
            service_id=self.service.id,
            scheduled_at=datetime(2027, 1, 15, 10, 30, tzinfo=timezone.utc),
            address="42 Test Street",
            base_amount=399,
            status="completed",
        )
        self.invoice = Invoice(
            id="invoice-1",
            invoice_number="INV-TEST-1",
            booking_id=self.booking.id,
            base_amount=399,
            approved_addons=[],
            total_amount=399,
            payment_status="unpaid",
        )
        self.db.add_all([self.customer, self.agency, self.service, self.booking, self.invoice])
        self.db.commit()

    def tearDown(self):
        (
            settings.razorpay_key_id,
            settings.razorpay_key_secret,
            settings.razorpay_webhook_secret,
            settings.razorpay_live_payments_enabled,
        ) = self.original_settings
        self.db.close()
        self.engine.dispose()

    @staticmethod
    def _provider_order():
        class FakeResponse:
            def raise_for_status(self):
                return None

            @staticmethod
            def json():
                return {"id": "order-test-1", "amount": 39900, "currency": "INR"}

        return FakeResponse()

    def _create_order(self):
        with patch("app.endpoint.v1.payments.router.httpx.post", return_value=self._provider_order()) as provider_call:
            response = create_payment_order(self.booking.id, self.db, self.customer)
        return response, provider_call

    @staticmethod
    def _request(body: bytes, headers: dict[str, str]) -> Request:
        scope = {
            "type": "http",
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": "/api/payments/razorpay/webhook",
            "raw_path": b"/api/payments/razorpay/webhook",
            "query_string": b"",
            "headers": [(key.lower().encode(), value.encode()) for key, value in headers.items()],
            "server": ("testserver", 80),
            "client": ("testclient", 12345),
        }

        async def receive():
            return {"type": "http.request", "body": body, "more_body": False}

        return Request(scope, receive)

    def test_create_order_uses_paise_and_reuses_provider_order(self):
        first, provider_call = self._create_order()
        second, _ = self._create_order()

        self.assertEqual(first["amount"], 39900)
        self.assertEqual(first["order_id"], "order-test-1")
        self.assertEqual(second["order_id"], first["order_id"])
        provider_call.assert_called_once()

    def test_free_invoice_cannot_create_a_payment_order(self):
        self.invoice.total_amount = 0
        self.invoice.payment_status = "free"
        self.db.commit()

        with patch("app.endpoint.v1.payments.router.httpx.post") as provider_call:
            with self.assertRaises(HTTPException) as error:
                create_payment_order(self.booking.id, self.db, self.customer)

        self.assertEqual(error.exception.status_code, 409)
        provider_call.assert_not_called()
        self.assertIsNone(self.db.scalar(select(PaymentOrder)))

    def test_invoice_breakdown_exposes_zero_platform_fee(self):
        response = get_invoice(self.booking.id, self.db, self.customer)

        self.assertEqual(response["base_amount"], 399)
        self.assertEqual(response["platform_fee_amount"], 0)
        self.assertEqual(response["total_amount"], 399)

    def test_cash_invoice_is_paid_only_after_customer_confirmation(self):
        response = confirm_cash_payment(self.booking.id, BackgroundTasks(), self.db, self.customer)

        self.assertEqual(response, {"payment_status": "paid", "payment_method": "cash"})
        self.db.refresh(self.invoice)
        self.assertEqual(self.invoice.payment_status, "paid")
        self.assertEqual(self.invoice.payment_method, "cash")
        notice = self.db.scalar(select(Notification).where(Notification.kind == "payment"))
        self.assertEqual(notice.title, "Cash payment confirmed")

    def test_cash_payment_cannot_be_confirmed_before_service_completion(self):
        self.booking.status = "in_progress"
        self.db.commit()

        with self.assertRaises(HTTPException) as error:
            confirm_cash_payment(self.booking.id, BackgroundTasks(), self.db, self.customer)

        self.assertEqual(error.exception.status_code, 409)
        self.assertEqual(self.invoice.payment_status, "unpaid")

    def test_invalid_checkout_signature_does_not_confirm_payment(self):
        self._create_order()
        with self.assertRaises(HTTPException) as error:
            verify_payment(
                PaymentVerification(
                    booking_id=self.booking.id,
                    razorpay_order_id="order-test-1",
                    razorpay_payment_id="payment-test-1",
                    razorpay_signature="invalid",
                ),
                self.db,
                self.customer,
            )

        self.assertEqual(error.exception.status_code, 400)
        payment_order = self.db.scalar(select(PaymentOrder))
        self.assertEqual(payment_order.status, "created")
        self.assertIsNone(payment_order.provider_payment_id)

    def test_captured_webhook_confirms_invoice_and_duplicate_is_idempotent(self):
        self._create_order()
        event_body = json.dumps({
            "event": "payment.captured",
            "payload": {
                "payment": {
                    "entity": {
                        "id": "payment-test-1",
                        "order_id": "order-test-1",
                        "amount": 39900,
                        "currency": "INR",
                    },
                },
            },
        }, separators=(",", ":")).encode()
        signature = hmac.new(
            settings.razorpay_webhook_secret.encode(), event_body, hashlib.sha256
        ).hexdigest()
        headers = {
            "x-razorpay-signature": signature,
            "x-razorpay-event-id": "event-test-1",
        }

        accepted = asyncio.run(razorpay_webhook(self._request(event_body, headers), self.db))
        duplicate = asyncio.run(razorpay_webhook(self._request(event_body, headers), self.db))

        self.assertEqual(accepted["status"], "accepted")
        self.assertEqual(duplicate["status"], "duplicate")
        self.db.refresh(self.invoice)
        self.assertEqual(self.invoice.payment_status, "paid")
        self.assertEqual(self.db.scalar(select(func.count()).select_from(PaymentWebhookEvent)), 1)
        self.assertEqual(self.db.scalar(select(func.count()).select_from(Notification)), 1)

    def test_invalid_webhook_signature_is_rejected(self):
        body = b'{"event":"payment.captured"}'
        with self.assertRaises(HTTPException) as error:
            asyncio.run(razorpay_webhook(
                self._request(body, {
                    "x-razorpay-signature": "invalid",
                    "x-razorpay-event-id": "event-test-invalid",
                }),
                self.db,
            ))
        self.assertEqual(error.exception.status_code, 400)
        self.assertEqual(self.db.scalar(select(func.count()).select_from(PaymentWebhookEvent)), 0)

    def test_partial_refund_is_idempotent_and_confirmed_by_webhook(self):
        self._create_order()
        payment_order = self.db.scalar(select(PaymentOrder))
        payment_order.status = "paid"
        payment_order.provider_payment_id = "payment-test-1"
        self.db.commit()

        class FakeRefundResponse:
            def raise_for_status(self):
                return None

            @staticmethod
            def json():
                return {
                    "id": "refund-test-1",
                    "payment_id": "payment-test-1",
                    "amount": 10000,
                    "currency": "INR",
                    "status": "pending",
                }

        refund_request = RefundCreate(amount_paise=10000, reason="Customer requested refund")
        with patch("app.endpoint.v1.payments.router.httpx.post", return_value=FakeRefundResponse()) as provider_call:
            result = create_payment_refund(
                self.booking.id,
                refund_request,
                "refund-test-key-1",
                self.db,
                self.agency,
            )
            retry = create_payment_refund(
                self.booking.id,
                refund_request,
                "refund-test-key-1",
                self.db,
                self.agency,
            )

        self.assertEqual(result["status"], "pending")
        self.assertEqual(retry["id"], result["id"])
        provider_call.assert_called_once()
        refund = self.db.scalar(select(PaymentRefund))
        with self.assertRaises(HTTPException) as pending_error:
            create_payment_refund(
                self.booking.id,
                RefundCreate(amount_paise=10000, reason="Another request"),
                "refund-test-key-2",
                self.db,
                self.agency,
            )
        self.assertEqual(pending_error.exception.status_code, 409)

        event_body = json.dumps({
            "event": "refund.processed",
            "payload": {
                "refund": {"entity": {
                    "id": "refund-test-1",
                    "amount": 10000,
                    "currency": "INR",
                    "payment_id": "payment-test-1",
                    "receipt": refund.receipt,
                    "status": "processed",
                }},
                "payment": {"entity": {"id": "payment-test-1"}},
            },
        }, separators=(",", ":")).encode()
        signature = hmac.new(
            settings.razorpay_webhook_secret.encode(), event_body, hashlib.sha256
        ).hexdigest()
        webhook_result = asyncio.run(razorpay_webhook(
            self._request(event_body, {
                "x-razorpay-signature": signature,
                "x-razorpay-event-id": "refund-event-test-1",
            }),
            self.db,
        ))

        self.assertEqual(webhook_result["status"], "accepted")
        self.db.refresh(self.invoice)
        self.db.refresh(payment_order)
        self.assertEqual(refund.status, "processed")
        self.assertEqual(self.invoice.payment_status, "partially_refunded")
        self.assertEqual(payment_order.status, "partially_refunded")

        with self.assertRaises(HTTPException) as error:
            create_payment_refund(
                self.booking.id,
                RefundCreate(amount_paise=30000, reason="Remaining balance request"),
                "refund-test-key-2",
                self.db,
                self.agency,
            )
        self.assertEqual(error.exception.status_code, 409)


if __name__ == "__main__":
    unittest.main()

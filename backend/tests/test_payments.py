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
from app.endpoint.v1.bookings.router import confirm_platform_fee
from app.endpoint.v1.invoices.router import get_invoice, set_invoice_platform_fee
from app.endpoint.v1.payments.router import (
    confirm_cash_payment,
    create_payment_order,
    create_payment_refund,
    get_payment_status,
    mark_online_payment_failed,
    razorpay_webhook,
    select_cash_payment,
    verify_payment,
    worker_confirm_cash_received,
)
from app.models import Booking, Invoice, Notification, PaymentOrder, PaymentRefund, PaymentWebhookEvent, Service, User
from app.schemas import InvoicePlatformFeeUpdate, PaymentFailureRequest, PaymentVerification, RefundCreate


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
        self.worker = User(
            id="worker-1",
            name="Test Worker",
            email="worker@example.test",
            mobile="+919876543212",
            role="worker",
            is_verified=True,
            is_active=True,
        )
        self.other_worker = User(
            id="worker-2",
            name="Other Worker",
            email="other.worker@example.test",
            mobile="+919876543213",
            role="worker",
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
            worker_id=self.worker.id,
            service_id=self.service.id,
            scheduled_at=datetime(2027, 1, 15, 10, 30, tzinfo=timezone.utc),
            address="42 Test Street",
            base_amount=399,
            status="completed",
            platform_fee_amount=0,
            platform_fee_saved_at=datetime(2027, 1, 15, 11, 0, tzinfo=timezone.utc),
            platform_fee_saved_by=self.agency.id,
            platform_fee_confirmed_at=datetime(2027, 1, 15, 11, 5, tzinfo=timezone.utc),
            platform_fee_confirmed_by=self.worker.id,
            payment_status="not_initiated",
        )
        self.db.add_all([self.customer, self.worker, self.other_worker, self.agency, self.service, self.booking])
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
    def _provider_order(amount_paise: int = 39900):
        class FakeResponse:
            def raise_for_status(self):
                return None

            @staticmethod
            def json():
                return {"id": "order-test-1", "amount": amount_paise, "currency": "INR"}

        return FakeResponse()

    def _create_order(self, amount_paise: int = 39900):
        with patch("app.endpoint.v1.payments.router.httpx.post", return_value=self._provider_order(amount_paise)) as provider_call:
            response = create_payment_order(self.booking.id, BackgroundTasks(), self.db, self.customer)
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

    def test_create_order_uses_paise_and_reuses_provider_order_without_generating_invoice(self):
        first, provider_call = self._create_order()
        second, _ = self._create_order()

        self.assertEqual(first["amount"], 39900)
        self.assertEqual(first["order_id"], "order-test-1")
        self.assertEqual(second["order_id"], first["order_id"])
        provider_call.assert_called_once()
        self.assertIsNone(self.db.scalar(select(Invoice).where(Invoice.booking_id == self.booking.id)))
        self.db.refresh(self.booking)
        self.assertEqual(self.booking.payment_status, "processing")
        self.assertEqual(self.booking.payment_method, "online")

    def test_free_booking_cannot_create_a_payment_order(self):
        self.booking.base_amount = 0
        self.booking.platform_fee_amount = 0
        self.db.commit()

        with patch("app.endpoint.v1.payments.router.httpx.post") as provider_call:
            with self.assertRaises(HTTPException) as error:
                create_payment_order(self.booking.id, BackgroundTasks(), self.db, self.customer)

        self.assertEqual(error.exception.status_code, 409)
        provider_call.assert_not_called()
        self.assertIsNone(self.db.scalar(select(PaymentOrder)))

    def test_payment_blocked_until_assigned_worker_sets_platform_fee(self):
        self.booking.platform_fee_saved_at = None
        self.booking.platform_fee_amount = None
        self.booking.platform_fee_confirmed_at = None
        self.booking.platform_fee_confirmed_by = None
        self.db.commit()

        # Admin (agency), customer, and unassigned worker cannot set or modify platform fee
        for unauth_user in (self.agency, self.customer, self.other_worker):
            with self.assertRaises(HTTPException) as unauth_err:
                set_invoice_platform_fee(
                    self.booking.id,
                    InvoicePlatformFeeUpdate(platform_fee=50),
                    BackgroundTasks(),
                    self.db,
                    unauth_user,
                )
            self.assertIn(unauth_err.exception.status_code, (403, 404))

        # Before worker sets fee, customer payment and invoice access are blocked
        with self.assertRaises(HTTPException) as blocked_cash:
            select_cash_payment(self.booking.id, BackgroundTasks(), self.db, self.customer)
        self.assertEqual(blocked_cash.exception.status_code, 409)
        with self.assertRaises(HTTPException) as blocked_inv:
            get_invoice(self.booking.id, self.db, self.customer)
        self.assertEqual(blocked_inv.exception.status_code, 404)

        # Assigned worker saves and confirms fee -> customer can choose payment; order uses 399 + 50 = 449
        draft = set_invoice_platform_fee(
            self.booking.id,
            InvoicePlatformFeeUpdate(platform_fee=50),
            BackgroundTasks(),
            self.db,
            self.worker,
        )
        self.assertEqual(draft["platform_fee_amount"], 50)
        self.assertEqual(draft["invoice_status"], "not_generated")
        order, _ = self._create_order(amount_paise=44900)
        self.assertEqual(order["amount"], 44900)

    def test_cash_flow_requires_assigned_worker_payment_received_and_generates_single_invoice(self):
        # Customer selects Cash -> Pending, NO invoice yet
        selected = select_cash_payment(self.booking.id, BackgroundTasks(), self.db, self.customer)
        self.assertEqual(selected, {"payment_status": "pending", "payment_method": "cash", "invoice_status": "not_generated"})
        self.assertIsNone(self.db.scalar(select(Invoice).where(Invoice.booking_id == self.booking.id)))

        # Customer cannot self-confirm cash receipt
        with self.assertRaises(HTTPException) as cust_err:
            confirm_cash_payment(self.booking.id, BackgroundTasks(), self.db, self.customer)
        self.assertEqual(cust_err.exception.status_code, 409)

        # Unassigned worker cannot confirm cash receipt
        with self.assertRaises(HTTPException) as other_err:
            worker_confirm_cash_received(self.booking.id, BackgroundTasks(), self.db, self.other_worker)
        self.assertEqual(other_err.exception.status_code, 403)

        # Assigned worker clicks Payment Received -> Paid + single Invoice generated
        received = worker_confirm_cash_received(self.booking.id, BackgroundTasks(), self.db, self.worker)
        self.assertEqual(received["payment_status"], "paid")
        self.assertEqual(received["payment_method"], "cash")
        self.assertEqual(received["invoice_status"], "generated")

        # Repeated clicks / refreshes do not duplicate invoice
        duplicate = worker_confirm_cash_received(self.booking.id, BackgroundTasks(), self.db, self.worker)
        self.assertEqual(duplicate["invoice_number"], received["invoice_number"])
        self.assertEqual(self.db.scalar(select(func.count()).select_from(Invoice).where(Invoice.booking_id == self.booking.id)), 1)

        inv = get_invoice(self.booking.id, self.db, self.customer)
        self.assertEqual(inv["payment_status"], "paid")
        self.assertEqual(inv["payment_method"], "cash")
        self.assertEqual(inv["booking_id"], "WC-TEST-1")
        self.assertEqual(inv["total_amount"], 399)

    def test_online_verify_marks_paid_and_prevents_manual_worker_confirmation(self):
        self._create_order()
        signature = hmac.new(
            settings.razorpay_key_secret.encode(),
            b"order-test-1|payment-test-1",
            hashlib.sha256,
        ).hexdigest()
        res = verify_payment(
            PaymentVerification(
                booking_id=self.booking.id,
                razorpay_order_id="order-test-1",
                razorpay_payment_id="payment-test-1",
                razorpay_signature=signature,
            ),
            BackgroundTasks(),
            self.db,
            self.customer,
        )
        self.assertEqual(res["payment_status"], "paid")
        self.assertEqual(res["payment_method"], "online")
        self.assertEqual(res["invoice_status"], "generated")

        # Worker cannot manually mark online payment as received
        with self.assertRaises(HTTPException) as online_err:
            worker_confirm_cash_received(self.booking.id, BackgroundTasks(), self.db, self.worker)
        self.assertEqual(online_err.exception.status_code, 409)

        status_view = get_payment_status(self.booking.id, self.db, self.worker)
        self.assertEqual(status_view["payment_status"], "paid")
        self.assertEqual(status_view["invoice_status"], "generated")

    def test_invalid_signature_and_failed_online_payment_do_not_generate_invoice(self):
        self._create_order()
        with self.assertRaises(HTTPException) as error:
            verify_payment(
                PaymentVerification(
                    booking_id=self.booking.id,
                    razorpay_order_id="order-test-1",
                    razorpay_payment_id="payment-test-1",
                    razorpay_signature="invalid",
                ),
                BackgroundTasks(),
                self.db,
                self.customer,
            )

        self.assertEqual(error.exception.status_code, 400)
        payment_order = self.db.scalar(select(PaymentOrder))
        self.assertEqual(payment_order.status, "failed")
        self.assertIsNone(payment_order.provider_payment_id)
        self.assertIsNone(self.db.scalar(select(Invoice).where(Invoice.booking_id == self.booking.id)))

        fail_res = mark_online_payment_failed(
            self.booking.id,
            PaymentFailureRequest(razorpay_order_id="order-test-1", reason="Cancelled in bank popup"),
            BackgroundTasks(),
            self.db,
            self.customer,
        )
        self.assertEqual(fail_res["payment_status"], "failed")
        self.assertEqual(fail_res["invoice_status"], "not_generated")
        with self.assertRaises(HTTPException) as inv_err:
            get_invoice(self.booking.id, self.db, self.customer)
        self.assertEqual(inv_err.exception.status_code, 404)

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

        accepted = asyncio.run(razorpay_webhook(self._request(event_body, headers), BackgroundTasks(), self.db))
        duplicate = asyncio.run(razorpay_webhook(self._request(event_body, headers), BackgroundTasks(), self.db))

        self.assertEqual(accepted["status"], "accepted")
        self.assertEqual(duplicate["status"], "duplicate")
        invoice = self.db.scalar(select(Invoice).where(Invoice.booking_id == self.booking.id))
        self.assertIsNotNone(invoice)
        self.assertEqual(invoice.payment_status, "paid")
        self.assertEqual(invoice.payment_method, "online")
        self.assertEqual(self.db.scalar(select(func.count()).select_from(PaymentWebhookEvent)), 1)

    def test_invalid_webhook_signature_is_rejected(self):
        body = b'{"event":"payment.captured"}'
        with self.assertRaises(HTTPException) as error:
            asyncio.run(razorpay_webhook(
                self._request(body, {
                    "x-razorpay-signature": "invalid",
                    "x-razorpay-event-id": "event-test-invalid",
                }),
                BackgroundTasks(),
                self.db,
            ))
        self.assertEqual(error.exception.status_code, 400)
        self.assertEqual(self.db.scalar(select(func.count()).select_from(PaymentWebhookEvent)), 0)

    def test_partial_refund_is_idempotent_and_confirmed_by_webhook(self):
        self._create_order()
        signature = hmac.new(
            settings.razorpay_key_secret.encode(),
            b"order-test-1|payment-test-1",
            hashlib.sha256,
        ).hexdigest()
        verify_payment(
            PaymentVerification(
                booking_id=self.booking.id,
                razorpay_order_id="order-test-1",
                razorpay_payment_id="payment-test-1",
                razorpay_signature=signature,
            ),
            BackgroundTasks(),
            self.db,
            self.customer,
        )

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
        wh_signature = hmac.new(
            settings.razorpay_webhook_secret.encode(), event_body, hashlib.sha256
        ).hexdigest()
        webhook_result = asyncio.run(razorpay_webhook(
            self._request(event_body, {
                "x-razorpay-signature": wh_signature,
                "x-razorpay-event-id": "refund-event-test-1",
            }),
            BackgroundTasks(),
            self.db,
        ))

        self.assertEqual(webhook_result["status"], "accepted")
        invoice = self.db.scalar(select(Invoice).where(Invoice.booking_id == self.booking.id))
        payment_order = self.db.scalar(select(PaymentOrder))
        self.assertEqual(refund.status, "processed")
        self.assertEqual(invoice.payment_status, "partially_refunded")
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

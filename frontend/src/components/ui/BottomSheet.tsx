import { Drawer } from 'vaul';
import type { ReactNode } from 'react';

/** Responsive, keyboard accessible modal drawer for actions that originate in a screen. */
export function BottomSheet({ open, onOpenChange, title, children }: { open: boolean; onOpenChange: (open: boolean) => void; title: string; children: ReactNode }) {
  return <Drawer.Root open={open} onOpenChange={onOpenChange} shouldScaleBackground>
    <Drawer.Portal>
      <Drawer.Overlay className="sheet-overlay" />
      <Drawer.Content className="sheet-content">
        <div className="sheet-header">
          <div className="sheet-handle" />
          <Drawer.Title className="sheet-title">{title}</Drawer.Title>
          <Drawer.Description className="sr-only">Dialog panel</Drawer.Description>
        </div>
        <div className="sheet-body">{children}</div>
      </Drawer.Content>
    </Drawer.Portal>
  </Drawer.Root>;
}

import { shallowRef, type ShallowRef } from "vue";

export interface MenuAim<T> {
	/** `getAim`'s result for the last right-click's target; null before the first. */
	aimed: ShallowRef<T | null>;
	onPointerdown: (event: PointerEvent) => void;
	onContextmenu: (event: MouseEvent) => void;
}

/**
 * What a right-click lands on, for an ActionContextMenu whose groups follow it. The right button's
 * pointerdown (or a Mac's Control-click) takes the aim, so the menu has drawn the new groups before
 * its contextmenu event reads them; a keyboard's menu key, with no pointerdown, aims on contextmenu.
 * Bind both as capture listeners on an element inside the menu.
 */
export function useMenuAim<T>(getAim: (target: EventTarget | null) => T): MenuAim<T> {
	const aimed = shallowRef<T | null>(null);
	const aimAt = (event: Event) => (aimed.value = getAim(event.target));
	return {
		aimed,
		onPointerdown: (event) => {
			if (event.button === 2 || event.ctrlKey) aimAt(event);
		},
		onContextmenu: aimAt,
	};
}

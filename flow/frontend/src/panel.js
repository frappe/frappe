import { inject } from "vue";

// How one mount of the chat is hosted: in the launcher's panel, where the page around it is Desk
// ("desk") or a frappe-ui app ("app"); on a page of a frappe-ui app (`embedded`), which keeps the
// address, the theme, the tab's title and its keys; or on /flow, which alone has the window to
// itself. Each mount has its own, so a panel and an app's page in one window cannot change each
// other's. `askedSession` is the chat an app asked for, which says why when it can't open; the
// chat a host reopens by itself does not
export function hostMode(props) {
	const inPanel = Boolean(props.panel);
	const embedded = !inPanel && Boolean(props.embedded);
	return {
		inPanel,
		panelHost: props.panel || null,
		embedded,
		ownsWindow: !inPanel && !embedded,
		get askedSession() {
			return props.asked || null;
		},
	};
}

const STANDALONE = hostMode({});

export const useHostMode = () => inject("flowMode", STANDALONE);

import { dialog } from "frappe-ui";
import { translate as __ } from "../../utils/translate";
import type { EmailAccount } from "./types";

/**
 * Runs `save` for `changes` to `account`, first asking when they turn off a direction it is the
 * default for, since the site then has no default account to receive or send with.
 */
export function confirmDefaultsOff(
  account: Pick<
    EmailAccount,
    "email_account_name" | "default_incoming" | "default_outgoing"
  >,
  changes: Record<string, unknown>,
  save: () => void,
) {
  const off = (["incoming", "outgoing"] as const).filter(
    (kind) => account[`default_${kind}`] && changes[`enable_${kind}`] === 0,
  );
  if (!off.length) return save();
  const name = account.email_account_name;
  dialog.confirm({
    title: __("Turn off the default account?"),
    message:
      off.length === 2
        ? __(
            "{0} is the default incoming and outgoing account. Turn these off and you won't be able to receive or send email.",
            [name],
          )
        : off[0] === "incoming"
          ? __(
              "{0} is the default incoming account. Turn this off and you won't be able to receive email.",
              [name],
            )
          : __(
              "{0} is the default outgoing account. Turn this off and you won't be able to send email.",
              [name],
            ),
    confirmLabel: __("Turn off"),
    cancelLabel: __("Cancel", [], "Secondary button in warning dialog"),
    onConfirm({ close }) {
      close();
      save();
    },
  });
}

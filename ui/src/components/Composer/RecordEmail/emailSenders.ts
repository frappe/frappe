import { call } from "frappe-ui";
import type { Recipient } from "../types";

/** The From row's choices and the one picked. */
export type SenderChoice = { senders: Recipient[]; from: string };

type ContactOption = { value: string; label?: string; description?: string };

/** A From row only with two or more; one is used as is; none leaves the server's default. */
export function chooseSender(
  senders: Recipient[],
  user: string,
  current: string
): SenderChoice {
  const emails = senders.map((sender) => sender.email);
  if (emails.length > 1) {
    const from =
      [current, user].find((one) => emails.includes(one)) ?? emails[0];
    return { senders, from };
  }
  return { senders, from: emails[0] ?? "" };
}

export async function searchRecipients(query: string): Promise<Recipient[]> {
  const options = await call<ContactOption[]>("frappe.email.get_contact_list", {
    txt: query,
  });
  return options.map((option) => ({
    email: option.value,
    label: option.description || undefined,
  }));
}

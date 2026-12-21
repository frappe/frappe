import { call } from "frappe-ui";

export interface EmailTemplateOption {
  name: string;
  subject?: string;
  use_html?: 0 | 1;
  response?: string;
  response_html?: string;
}

const LIMIT = 50;

const lists = new Map<string, EmailTemplateOption[]>();

/** The doctype's templates as last read this session, to show while a fresh read runs. */
export function cachedEmailTemplates(
  doctype: string
): EmailTemplateOption[] | undefined {
  return lists.get(doctype);
}

/** Reads the templates made for the doctype, or for none, and keeps them for the next open. */
export async function listEmailTemplates(
  doctype: string
): Promise<EmailTemplateOption[]> {
  const list = await fetchTemplates(doctype);
  lists.set(doctype, list);
  return list;
}

/** Forgets the session's lists; for tests. */
export function resetEmailTemplates() {
  lists.clear();
}

function fetchTemplates(doctype: string) {
  return call<EmailTemplateOption[]>("frappe.client.get_list", {
    doctype: "Email Template",
    fields: ["name", "subject", "use_html", "response", "response_html"],
    or_filters: [
      ["reference_doctype", "=", doctype],
      ["reference_doctype", "is", "not set"],
    ],
    order_by: "name asc",
    limit_page_length: LIMIT,
  });
}

/** The template's subject and message, rendered with the record's fields as `{{ field }}` and `{{ doc.field }}`. */
export function renderEmailTemplate(
  template: string,
  doc: Record<string, any>,
  sender?: string
): Promise<{ subject: string; message: string }> {
  return call(
    "frappe.email.doctype.email_template.email_template.get_email_template",
    {
      template_name: template,
      doc: { ...doc, doc },
      sender: sender || undefined,
    }
  );
}

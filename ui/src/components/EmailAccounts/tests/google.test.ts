import { expect, it, vi } from "vitest";

vi.mock("frappe-ui", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

import { ADMIN_CONSOLE, adminRequest, adminSteps } from "../google";

it("copies the same steps the admin sees, with the console link and client ID", () => {
  const text = adminRequest("123.apps.googleusercontent.com");
  for (const step of adminSteps("123.apps.googleusercontent.com")) {
    expect(text).toContain(`${step.title}: ${step.description}`);
  }
  expect(text).toContain("Security → Access and data control → API controls");
  expect(text).toContain(ADMIN_CONSOLE);
  expect(text).toContain("123.apps.googleusercontent.com");
});

it("says to search for Frappe when there is no client ID", () => {
  expect(adminRequest(null)).toContain("then search for Frappe.");
  expect(adminRequest(null)).not.toContain("this client ID");
});

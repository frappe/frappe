// A phone value splits into its country and number, and a new number starts in a likely country.
import { afterEach, describe, expect, it, vi } from "vitest";
import {
  countries,
  defaultCountry,
  guessCountryFromTimezone,
  joinPhoneDetails,
  splitPhoneDetails,
} from "../utils";

const india = countries.find((c) => c.code === "in")!;
const options = Intl.DateTimeFormat.prototype.resolvedOptions;

afterEach(() => {
  vi.restoreAllMocks();
  delete (window as any).sysdefaults;
});

/** Chrome's `Intl`: it answers with a zone's old name, whichever name it is asked for. */
function browserIn(timeZone: string, renamed: Record<string, string> = {}) {
  vi.spyOn(Intl.DateTimeFormat.prototype, "resolvedOptions").mockImplementation(function (
    this: Intl.DateTimeFormat
  ) {
    const asked = options.call(this);
    const isSystem = asked.timeZone === systemZone;
    return { ...asked, timeZone: isSystem ? timeZone : renamed[asked.timeZone] ?? asked.timeZone };
  });
}
const systemZone = options.call(new Intl.DateTimeFormat()).timeZone;

describe("splitPhoneDetails", () => {
  it.each([
    ["+91-7666980887", "in", "7666980887"],
    ["+917666980887", "in", "7666980887"],
    ["+91 76669 80887", "in", "76669 80887"],
    [" +91 - 7666980887 ", "in", "7666980887"],
    ["+44-2079460958", "gb", "2079460958"],
    ["7666980887", undefined, "7666980887"],
    ["", undefined, ""],
  ])("splits %s", (value, code, number) => {
    const details = splitPhoneDetails(value);
    expect(details.country?.code).toBe(code);
    expect(details.number).toBe(number);
  });
});

describe("joinPhoneDetails", () => {
  it.each([
    ["7666980887", "+91-7666980887"],
    [" 7666980887 ", "+91-7666980887"],
    ["", ""],
    ["  ", ""],
    ["+9", "+9"],
  ])("joins %j", (number, value) => {
    expect(joinPhoneDetails(india, number)).toBe(value);
  });
});

describe("the country of a new number", () => {
  it("reads a timezone the browser names by its old name", () => {
    browserIn("Asia/Calcutta", { "Asia/Kolkata": "Asia/Calcutta" });
    expect(guessCountryFromTimezone()?.code).toBe("in");
  });

  it("is the main country of a shared timezone", () => {
    browserIn("Europe/London");
    expect(guessCountryFromTimezone()?.code).toBe("gb");
  });

  it("is the site's country when the timezone names none", () => {
    browserIn("Etc/Unknown");
    expect(defaultCountry()).toBeNull();
    (window as any).sysdefaults = { country: "India" };
    expect(defaultCountry()?.code).toBe("in");
  });
});

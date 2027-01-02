import countriesJson from "../../../../frappe/geo/country_info.json";
import { get_country_flag_url } from "../../../../frappe/public/js/frappe/utils/country_flag_url.js";
import type { Country } from "./types";

export interface PhoneDetails {
  /** Matched country, or `null` when the value carries no recognizable ISD. */
  country: Country | null;

  /** National number part of the value. */
  number: string;
}

// Sourced from the framework's canonical country dataset
// (`frappe/geo/country_info.json`); the extra currency/format fields it
// carries are unused here.
const countryData = countriesJson as Record<
  string,
  { code: string; isd?: string; timezones?: string[] }
>;

// Built once per app. Entries without a dial code (uninhabited
// territories) can't be picked in a phone control.
export const countries: readonly Country[] = Object.entries(countryData)
  .filter(([, info]) => info.isd)
  .map(([name, info]) => ({ name, code: info.code, isd: info.isd as string }))
  .sort((a, b) => a.name.localeCompare(b.name));

// Where several countries share a timezone or a dial code, the one most numbers belong to;
// elsewhere the first by name is right.
const MAIN_COUNTRIES = ["cw", "fi", "gb", "no", "re", "rs", "ru", "us"];

function mainCountry(matches: Country[]): Country | undefined {
  return matches.find((c) => MAIN_COUNTRIES.includes(c.code)) ?? matches[0];
}

/**
 * Country of the browser's system timezone via `country_info.json` — a
 * location guess with no permission prompt or network call. `null` when
 * the zone is unknown.
 */
export function guessCountryFromTimezone(): Country | null {
  const timezone = getBrowserTimezone();
  if (!guesses.has(timezone)) guesses.set(timezone, findByTimezone(timezone));
  return guesses.get(timezone)!;
}

const guesses = new Map<string, Country | null>();

// Chrome names some zones by their old name ("Asia/Calcutta"), which the dataset does not
// list: `Intl` gives both names the same answer, so compare those.
function findByTimezone(timezone: string): Country | null {
  const inZone = (isSame: (zone: string) => boolean) =>
    mainCountry(countries.filter((c) => countryData[c.name].timezones?.some(isSame)));
  return (
    inZone((zone) => zone === timezone) ??
    inZone((zone) => canonicalTimezone(zone) === timezone) ??
    null
  );
}

function canonicalTimezone(timeZone: string): string {
  try {
    return new Intl.DateTimeFormat("en", { timeZone }).resolvedOptions().timeZone;
  } catch {
    return timeZone;
  }
}

/** The country a new number starts with: where the browser is, else the site's own country. */
export function defaultCountry(): Country | null {
  const site = (window as { sysdefaults?: { country?: string } }).sysdefaults?.country;
  return guessCountryFromTimezone() ?? countries.find((c) => c.name === site) ?? null;
}

export function splitPhoneDetails(phone: string): PhoneDetails {
  const value = phone.trim();

  // 1. "+91-9876…" — text before the first hyphen is an exact ISD.
  const [beforeHyphen, ...afterHyphen] = value.split("-");
  if (afterHyphen.length) {
    const country = findByIsd(beforeHyphen.trim());
    if (country) return { country, number: afterHyphen.join("-").trim() };
  }

  // 2. "+919876…" — no hyphen: the longest matching ISD wins, so
  //    "+1242…" is the Bahamas, not the US (+1).
  const isd = countries
    .filter((c) => value.startsWith(c.isd))
    .map((c) => c.isd)
    .sort((a, b) => b.length - a.length)
    .at(0);
  const country = isd ? findByIsd(isd) : undefined;
  if (country) {
    return { country, number: value.slice(country.isd.length).replace(/^[\s-]+/, "") };
  }

  // 3. "9876…" — a national number with no recognizable ISD.
  return { country: null, number: value };
}

// Dial codes shared by several territories (e.g. +1 US/Canada, +599
// Bonaire/Curaçao)
function findByIsd(isd: string): Country | undefined {
  const matches = countries.filter((c) => c.isd === isd);
  if (matches.length <= 1) return matches[0];
  const local = guessCountryFromTimezone();
  return matches.find((c) => c.code === local?.code) ?? mainCountry(matches);
}

/**
 * Joins into the canonical `"<isd>-<number>"`; `''` when the number is empty. A number that
 * still starts with "+" has a dial code no country matched yet, so it stays as typed.
 */
export function joinPhoneDetails(country: Country | null, number: string): string {
  const typed = number.trim();
  if (!typed) return "";
  return country && !typed.startsWith("+") ? `${country.isd}-${typed}` : typed;
}

export function getCountryFromCode(code?: string | null): Country | null {
  if (!code) return null;
  return countries.find((c) => c.code === code.toLowerCase()) ?? null;
}

export function getFlagUrl(country: Country): string {
  return get_country_flag_url(country.code);
}

function getBrowserTimezone(): string {
  return Intl.DateTimeFormat().resolvedOptions().timeZone;
}

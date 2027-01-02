// @framework/ui translates through the page's global __; /flow's page has none, only its messages.
// A module of its own, imported first: modules that translate at load run before island.js's body
import { __ } from "@flow/ui-core/translate.js";

globalThis.__ ??= __;

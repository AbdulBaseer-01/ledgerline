// Unit tests for the pure formatting and URL helpers.
// Run with `npm test` (Node's built-in test runner; Node 22.18+/24 strips the TypeScript types).
import assert from "node:assert/strict";
import { test } from "node:test";
import { addDays, change, compactNum, date, money, monthLabel, num, pct, setCurrency, titleCase } from "../../src/lib/format.ts";
import { withQuery } from "../../src/lib/api.ts";

test("num handles missing values and digits", () => {
  assert.equal(num(null), "—");
  assert.equal(num(Number.NaN), "—");
  assert.equal(num(1234567), "1,234,567");
  assert.equal(num(12.345, 1), "12.3");
  assert.equal(num(12.345, 2), "12.35");
});

test("compactNum keeps small numbers exact and abbreviates large ones", () => {
  assert.equal(compactNum(9999), "9,999");
  assert.equal(compactNum(623000), "623K");
  assert.equal(compactNum(undefined), "—");
});

test("money follows the configured currency", () => {
  setCurrency("USD");
  assert.equal(money(1234.5), "$1,235");
  assert.equal(money(1234.5, { cents: true }), "$1,234.50");
  assert.equal(money(64689935, { compact: true }), "$64.7M");
  setCurrency("EUR");
  assert.equal(money(10, { cents: true }), "€10.00");
  setCurrency("USD");
});

test("pct and change", () => {
  assert.equal(pct(3.849), "3.8%");
  assert.equal(pct(3.849, 1, true), "+3.8%");
  assert.equal(pct(-2, 0, true), "-2%");
  assert.equal(change(110, 100), 10);
  assert.equal(change(5, 0), null); // no baseline: no percentage
});

test("dates are formatted without timezone shifts", () => {
  assert.equal(date("2018-01-01"), "1 Jan");
  assert.equal(date("2017-12-31", "long"), "31 Dec 2017");
  assert.equal(date("2017-07-05T10:00:00", "month"), "Jul 2017");
  assert.equal(date(null), "—");
  assert.equal(monthLabel("2017-11"), "Nov 17");
});

test("addDays crosses month, year and leap-day boundaries", () => {
  assert.equal(addDays("2018-01-01", -1), "2017-12-31");
  assert.equal(addDays("2016-02-28", 1), "2016-02-29");
  assert.equal(addDays("2017-12-31", -364), "2017-01-01");
});

test("titleCase turns API enums into labels", () => {
  assert.equal(titleCase("opening_balance"), "Opening Balance");
  assert.equal(titleCase("no sales"), "No Sales");
});

test("withQuery drops empty values and appends to existing queries", () => {
  assert.equal(withQuery("/products"), "/products");
  assert.equal(withQuery("/products", { q: "", page: 2, archived: false, sup: null }), "/products?page=2&archived=false");
  assert.equal(withQuery("/x?a=1", { b: "c d" }), "/x?a=1&b=c+d");
});

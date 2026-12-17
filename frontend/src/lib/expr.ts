/**
 * The browser's copy of the rule expression language (backend/app/expr.py), for running the code
 * checks when the API can't be reached. It follows Python's rules where they differ from JavaScript's:
 * what counts as true, 1 == true, str() of a list, float sums, date formats, regular expressions, and
 * comparing a number with a string being an error (the check then can't run). Where the browser can't
 * be sure of Python's answer (a whole number that may have been 10.0, \w on non-ASCII text, a pattern
 * feature JavaScript lacks) it refuses with an ExpressionError, so the rule can't run here rather than
 * answer differently. `offline-parity.json`, written by the server, holds the cases both sides are tested on.
 */

export class ExpressionError extends Error {}

export type Asker = (text: string, spec: Record<string, unknown>) => number;

type Dict = Record<string, unknown>;
const isDict = (v: unknown): v is Dict => typeof v === "object" && v !== null && !Array.isArray(v);
const isNum = (v: unknown): v is number | boolean => typeof v === "number" || typeof v === "boolean";
const num = (v: number | boolean) => Number(v);

const MISSING = Symbol("missing");
/** A dict's own value for a key, never one inherited from JavaScript's Object (constructor, toString…). */
export function own(o: Dict, key: string): unknown {
  return Object.prototype.hasOwnProperty.call(o, key) ? Object.getOwnPropertyDescriptor(o, key)!.value : MISSING;
}
export const has = (o: Dict, key: string) => own(o, key) !== MISSING;

/** The characters Python's \s and str.strip() treat as space. */
const PY_SPACE = "\\t\\n\\v\\f\\r\\x1c-\\x20\\x85\\xa0\\u1680\\u2000-\\u200a\\u2028\\u2029\\u202f\\u205f\\u3000";
const EDGE_SPACE = new RegExp(`^[${PY_SPACE}]+|[${PY_SPACE}]+$`, "g");
const END_SPACE = new RegExp(`[${PY_SPACE}]+$`);
export const pyStrip = (s: string) => s.replace(EDGE_SPACE, "");
const pyRstrip = (s: string) => s.replace(END_SPACE, "");

const refuse = (what: string) => new ExpressionError(`the browser can't check ${what} the way the server does`);

/** Python's truth: None, 0, "", [] and {} are false. */
export function truthy(v: unknown): boolean {
  if (v === null || v === undefined) return false;
  if (typeof v === "boolean") return v;
  if (typeof v === "number") return v !== 0;
  if (typeof v === "string" || Array.isArray(v)) return v.length > 0;
  if (isDict(v)) return Object.keys(v).length > 0;
  return true;
}

function pyFloat(n: number, wholeAsInt: boolean): string {
  if (Number.isInteger(n)) {
    // JSON turns 10.0 into 10, so Python's "10" and "10.0" can't be told apart here
    if (wholeAsInt) return Math.abs(n) < 2 ** 53 ? String(n) : BigInt(n).toString();
    throw refuse("a whole number as text");
  }
  const [mantissa, exp] = n.toExponential().split("e");
  const e = Number(exp);
  if (e >= -4 && e < 16) return String(n);
  return `${mantissa}e${e < 0 ? "-" : "+"}${String(Math.abs(e)).padStart(2, "0")}`;
}

function pyQuote(s: string): string {
  const q = s.includes("'") && !s.includes('"') ? '"' : "'";
  let out = "";
  for (const ch of s) {
    const c = ch.codePointAt(0)!;
    if (ch === "\\" || ch === q) out += `\\${ch}`;
    else if (ch === "\n") out += "\\n";
    else if (ch === "\r") out += "\\r";
    else if (ch === "\t") out += "\\t";
    else if (c < 0x20 || (c >= 0x7f && c < 0xa0)) out += `\\x${c.toString(16).padStart(2, "0")}`;
    else out += ch;
  }
  return q + out + q;
}

/**
 * Python's str() for the values a report holds. A whole number is refused, since JSON loses whether it
 * was 10 or 10.0, unless `wholeAsInt` (the server's evidence prints whole numbers without the ".0").
 */
export function pyStr(v: unknown, wholeAsInt = false): string {
  const repr = (x: unknown): string => (typeof x === "string" ? pyQuote(x) : pyStr(x, wholeAsInt));
  if (v === null || v === undefined) return "None";
  if (typeof v === "boolean") return v ? "True" : "False";
  if (typeof v === "string") return v;
  if (typeof v === "number") return pyFloat(v, wholeAsInt);
  if (Array.isArray(v)) return `[${v.map(repr).join(", ")}]`;
  return `{${Object.entries(v as Dict)
    .map(([k, x]) => `${repr(k)}: ${repr(x)}`)
    .join(", ")}}`;
}

/** Compare strings by code point, as Python does (JavaScript compares UTF-16 units). */
function compareText(a: string, b: string): number {
  const A = Array.from(a);
  const B = Array.from(b);
  for (let i = 0; i < Math.min(A.length, B.length); i++) {
    const d = A[i].codePointAt(0)! - B[i].codePointAt(0)!;
    if (d) return d;
  }
  return A.length - B.length;
}

/** Python's ==: numbers and booleans compare as numbers; lists and dicts compare their contents. */
export function pyEq(a: unknown, b: unknown): boolean {
  if (a === undefined) a = null;
  if (b === undefined) b = null;
  if (isNum(a) && isNum(b)) return num(a) === num(b);
  if (Array.isArray(a) && Array.isArray(b)) return a.length === b.length && a.every((x, i) => pyEq(x, b[i]));
  if (isDict(a) && isDict(b)) {
    const keys = Object.keys(a);
    return keys.length === Object.keys(b).length && keys.every((k) => has(b, k) && pyEq(a[k], own(b, k)));
  }
  return a === b;
}

function compare(a: unknown, b: unknown): number {
  if (isNum(a) && isNum(b)) return num(a) - num(b);
  if (typeof a === "string" && typeof b === "string") return compareText(a, b);
  throw new TypeError(`'<' not supported between ${typeof a} and ${typeof b}`);
}

/** Iterate as Python does: a list's items, a string's characters, a dict's keys. */
function iterate(v: unknown): unknown[] {
  if (Array.isArray(v)) return v;
  if (typeof v === "string") return Array.from(v);
  if (isDict(v)) return Object.keys(v);
  throw new TypeError(`${typeof v} is not iterable`);
}

export function resolve(path: string, job: unknown, item: unknown = null): unknown {
  if (path === "@") return item;
  let value: unknown = path.startsWith("$.") ? job : item;
  for (const part of path.slice(2).split(".")) {
    let next: unknown = MISSING;
    if (isDict(value)) next = own(value, part);
    else if (Array.isArray(value) && /^\d+$/.test(part)) {
      const index = Number(part);
      next = index < value.length ? value[index] : MISSING;
    }
    if (next === MISSING) return null;
    value = next;
  }
  return value;
}

const isPath = (v: unknown): v is string =>
  typeof v === "string" && (v === "@" || v.startsWith("$.") || v.startsWith("@."));

const isPresent = (v: unknown) =>
  v === null || v === undefined
    ? false
    : typeof v === "string" || Array.isArray(v)
      ? v.length > 0
      : isDict(v)
        ? Object.keys(v).length > 0
        : true;

const DAY = 86_400_000;

function utc(y: number, m: number, d: number): number | null {
  const date = new Date(0);
  date.setUTCFullYear(y, m - 1, d); // unlike Date.UTC, keeps years 1 to 99
  return date.getUTCFullYear() === y && date.getUTCMonth() === m - 1 && date.getUTCDate() === d ? date.getTime() : null;
}

const isLeap = (y: number) => (y % 4 === 0 && y % 100 !== 0) || y % 400 === 0;

/** date.fromisoformat: YYYY-MM-DD, YYYYMMDD, and ISO weeks YYYY-Www[-D] or YYYYWww[D]. */
function asDate(v: unknown): number {
  const text = pyStr(v);
  const day = /^(\d{4})-(\d{2})-(\d{2})$/.exec(text) ?? /^(\d{4})(\d{2})(\d{2})$/.exec(text);
  const week = /^(\d{4})-W(\d{2})(?:-(\d))?$/.exec(text) ?? /^(\d{4})W(\d{2})(\d)?$/.exec(text);
  let time: number | null = null;
  if (day) {
    const [y, m, d] = day.slice(1).map(Number);
    if (y >= 1) time = utc(y, m, d);
  } else if (week) {
    const [y, w] = [Number(week[1]), Number(week[2])];
    const d = week[3] === undefined ? 1 : Number(week[3]);
    const jan1 = y >= 1 ? new Date(utc(y, 1, 1)!).getUTCDay() : 0; // 0 is Sunday
    const longYear = jan1 === 4 || (jan1 === 3 && isLeap(y));
    if (y >= 1 && w >= 1 && (w < 53 || (w === 53 && longYear)) && d >= 1 && d <= 7) {
      const jan4 = utc(y, 1, 4)!;
      const monday = jan4 - ((new Date(jan4).getUTCDay() + 6) % 7) * DAY;
      time = monday + ((w - 1) * 7 + d - 1) * DAY;
    }
  }
  if (time === null) throw new ExpressionError(`Invalid isoformat string: '${text}'`);
  return time;
}

/** Python's float sum since 3.12: Neumaier's compensated summation, so 0.1 ten times is 1.0. */
function pySum(values: number[]): number {
  let total = 0;
  let c = 0;
  for (const x of values) {
    const t = total + x;
    c += Math.abs(total) >= Math.abs(x) ? total - t + x : x - t + total;
    total = t;
  }
  return c && Number.isFinite(c) ? total + c : total;
}

// The server works out add, sub and mul together, so only numbers get through: "x" + "y" fails on the "-".
function arithmetic(op: string, a: unknown, b: unknown): number {
  if (!isNum(a) || !isNum(b)) throw new TypeError(`unsupported operand types for ${op}`);
  return op === "add" ? num(a) + num(b) : op === "sub" ? num(a) - num(b) : num(a) * num(b);
}

/**
 * Python's re.search(pattern, text, IGNORECASE) as a JavaScript RegExp. The safe differences are
 * translated (\A, \Z, $ before a final newline, ., \s, {,n}, (?P<n>…), (?P=n), leading (?i) and (?s));
 * \w, \d and \b on non-ASCII text, text outside the basic plane, and pattern features JavaScript
 * lacks are refused.
 */
function pyRegex(pattern: string, text: string): RegExp {
  let flags = "i";
  let i = 0;
  const lead = /^\(\?([a-zA-Z]+)\)/.exec(pattern);
  if (lead) {
    for (const f of lead[1]) {
      if (f === "s") flags += "s";
      else if (f !== "i" && f !== "u") throw refuse(`the pattern flag (?${f})`);
    }
    i = lead[0].length;
  }
  if (/[\ud800-\udfff]/.test(text)) throw refuse("a pattern on text with emoji or other astral characters");
  const ascii = /^[\x00-\x7f]*$/.test(text);
  let out = "";
  let inClass = false;
  while (i < pattern.length) {
    const ch = pattern[i];
    if (ch === "\\") {
      const next = pattern[i + 1] ?? "";
      i += 2;
      if ("wWdDbB".includes(next) && !ascii) throw refuse(`\\${next} on non-ASCII text`);
      if (next === "s") out += inClass ? PY_SPACE : `[${PY_SPACE}]`;
      else if (next === "S" && !inClass) out += `[^${PY_SPACE}]`;
      else if (next === "S") throw refuse("\\S inside a set");
      else if (next === "A" && !inClass) out += "^";
      else if (next === "Z" && !inClass) out += "$";
      else out += `\\${next}`;
      continue;
    }
    if (inClass) {
      if (ch === "]") inClass = false;
      out += ch;
      i++;
      continue;
    }
    if (ch === "[") {
      inClass = true;
      out += ch;
      i++;
      if (pattern[i] === "^") out += pattern[i++];
      if (pattern[i] === "]") {
        out += "\\]"; // a ] first in a set is a plain character in Python
        i++;
      }
      continue;
    }
    const rest = pattern.slice(i);
    const upTo = /^\{,(\d+)\}/.exec(rest);
    const backref = /^\(\?P=(\w+)\)/.exec(rest);
    if (ch === "$") out += "(?=\\n?$)";
    else if (ch === "." && !flags.includes("s")) out += "[^\\n]";
    else if (upTo) {
      out += `{0,${upTo[1]}}`;
      i += upTo[0].length;
      continue;
    } else if (backref) {
      out += `\\k<${backref[1]}>`;
      i += backref[0].length;
      continue;
    } else if (rest.startsWith("(?P<")) {
      out += "(?<";
      i += 4;
      continue;
    } else if (rest.startsWith("(?")) {
      if (!/^\(\?(?:[:=!]|<[=!])/.test(rest)) throw refuse(`the group ${rest.slice(0, 4)}…`);
      out += ch;
    } else if ("+*?}".includes(ch) && pattern[i + 1] === "+") throw refuse("a possessive quantifier");
    else out += ch;
    i++;
  }
  try {
    return new RegExp(out, flags);
  } catch (error) {
    throw refuse(`the pattern ${pattern} (${(error as Error).message})`);
  }
}

export function evaluate(
  expr: unknown,
  job: unknown,
  item: unknown = null,
  asker: Asker | null = phraseAsker,
): unknown {
  const ev = (e: unknown, it: unknown = item) => evaluate(e, job, it, asker);
  if (isPath(expr)) return resolve(expr, job, item);
  if (!isDict(expr)) return expr;

  const [[op, arg]] = Object.entries(expr) as [[string, never]];
  const args = arg as unknown[];
  switch (op) {
    case "and":
      return args.every((e) => truthy(ev(e)));
    case "or":
      return args.some((e) => truthy(ev(e)));
    case "not":
      return !truthy(ev(arg));
    case "present":
      return isPresent(ev(arg));
    case "absent":
      return !isPresent(ev(arg));
    case "eq":
    case "ne":
    case "gt":
    case "gte":
    case "lt":
    case "lte": {
      const left = ev(args[0]) ?? null;
      const right = ev(args[1]) ?? null;
      if (op === "eq") return pyEq(left, right);
      if (op === "ne") return !pyEq(left, right);
      if (left === null || right === null) return false;
      const c = compare(left, right);
      return op === "gt" ? c > 0 : op === "gte" ? c >= 0 : op === "lt" ? c < 0 : c <= 0;
    }
    case "in": {
      const needle = ev(args[0]);
      return (args[1] as unknown[]).some((x) => pyEq(needle, ev(x)));
    }
    case "add":
    case "sub":
    case "mul": {
      const left = ev(args[0]);
      const right = ev(args[1]);
      return arithmetic(op, truthy(left) ? left : 0, truthy(right) ? right : 0);
    }
    case "abs": {
      const value = ev(arg);
      const v = truthy(value) ? value : 0;
      if (!isNum(v)) throw new TypeError("bad operand type for abs()");
      return Math.abs(num(v));
    }
    case "len": {
      const value = ev(arg);
      if (typeof value === "string") return Array.from(value).length;
      if (Array.isArray(value)) return value.length;
      if (isDict(value)) return Object.keys(value).length;
      return 0;
    }
    case "min":
    case "max":
    case "sum": {
      const list = ev(args[0]);
      const field = args[1] as string;
      const values = iterate(truthy(list) ? list : [])
        .filter(isDict)
        .map((x) => own(x, field))
        .filter((v) => v !== MISSING && v !== null && v !== undefined);
      if (op === "sum") {
        if (!values.every(isNum)) throw new TypeError("unsupported operand type for sum");
        return pySum(values.map(num));
      }
      if (!values.length) return null;
      return values.reduce((best, v) => {
        const c = compare(v, best);
        return op === "min" ? (c < 0 ? v : best) : c > 0 ? v : best;
      });
    }
    case "contains_any": {
      const value = ev(args[0]);
      const text = pyStr(truthy(value) ? value : "").toLowerCase();
      return (args[1] as unknown[]).some((phrase) => text.includes(pyStr(phrase).toLowerCase()));
    }
    case "regex": {
      const value = ev(args[0]);
      const text = pyStr(truthy(value) ? value : "");
      const found = pyRegex(args[1] as string, text).exec(text);
      if (!found) return null;
      return found.length > 1 ? (found[1] ?? null) : found[0];
    }
    case "days_between": {
      const first = ev(args[0]);
      const second = ev(args[1]);
      if (!truthy(first) || !truthy(second)) return null;
      return Math.abs(Math.round((asDate(second) - asDate(first)) / DAY));
    }
    case "any":
    case "all": {
      const list = ev(args[0]);
      const items = iterate(truthy(list) ? list : []);
      const test = (it: unknown) => truthy(ev(args[1], it));
      return op === "any" ? items.some(test) : items.every(test);
    }
    case "ask": {
      if (!asker) throw new ExpressionError("this rule asks the text classifier, but no classifier was given");
      const spec = arg as Dict;
      const value = ev(spec.text);
      return asker(pyStr(truthy(value) ? value : ""), spec) >= 0.5;
    }
  }
  throw new ExpressionError(`unknown operator '${op}'`);
}

export type Answer = { question: string; probability: number; matched: string[]; engine: string; passage: string };

const PASSAGE_CHARS = 1200;

const SENTENCE_END = new RegExp(`(?<=[.!?])[${PY_SPACE}]+`);

/** The text in pieces of at most `limit` characters (code points, as Python counts), as the server splits it. */
export function passages(text: string, limit = PASSAGE_CHARS): string[] {
  const pieces: string[] = [];
  for (const paragraph of text.split("\n").map(pyStrip)) {
    if (Array.from(paragraph).length <= limit) {
      if (paragraph) pieces.push(paragraph);
      continue;
    }
    let run = "";
    let runLength = 0;
    for (const sentence of paragraph.split(SENTENCE_END)) {
      const chars = Array.from(sentence);
      for (let i = 0; i < chars.length; i += limit) {
        const cut = chars.slice(i, i + limit);
        if (run && runLength + 1 + cut.length > limit) {
          pieces.push(run);
          run = "";
          runLength = 0;
        }
        run = run ? `${run} ${cut.join("")}` : cut.join("");
        runLength += (runLength ? 1 : 0) + cut.length;
      }
    }
    pieces.push(run);
  }
  return pieces;
}

/** A passage cut to `limit` code points for a finding, as the server's _clip does. */
export function clip(text: string, limit = 500): string {
  const chars = Array.from(text);
  return chars.length <= limit ? text : pyRstrip(chars.slice(0, limit - 1).join("")) + "…";
}

/** The server's phrase matcher: each listed phrase found in the text raises the probability of "yes". */
export function askPhrases(text: string, spec: Record<string, unknown>): Answer {
  const phrases = ((spec.phrases as unknown[]) ?? []).map((p) => pyStr(p));
  const haystack = text.toLowerCase();
  const matched = phrases.filter((p) => haystack.includes(p.toLowerCase()));
  const probability = !pyStrip(haystack) ? 0.02 : !matched.length ? 0.12 : Math.min(0.97, 0.55 + 0.15 * matched.length);
  const passage =
    passages(text).find((p) => matched.length && p.toLowerCase().includes(matched[0].toLowerCase())) ?? "";
  return {
    question: pyStr(spec.question),
    probability: Math.round(probability * 100) / 100,
    matched,
    engine: "phrases",
    passage,
  };
}

function phraseAsker(text: string, spec: Record<string, unknown>): number {
  return askPhrases(text, spec).probability;
}

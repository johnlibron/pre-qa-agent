/**
 * The browser's copy of the rule expression language (backend/app/expr.py), for running the code
 * checks when the API can't be reached. It follows Python's rules where they differ from JavaScript's:
 * what counts as true, 1 == true, and comparing a number with a string being an error (the check then
 * can't run). `offline-parity.json`, written by the server, pins every case to the server's answer.
 */

export class ExpressionError extends Error {}

export type Asker = (text: string, spec: Record<string, unknown>) => number;

type Dict = Record<string, unknown>;
const isDict = (v: unknown): v is Dict => typeof v === "object" && v !== null && !Array.isArray(v);
const isNum = (v: unknown): v is number | boolean => typeof v === "number" || typeof v === "boolean";
const num = (v: number | boolean) => Number(v);

/** Python's truth: None, 0, "", [] and {} are false. */
export function truthy(v: unknown): boolean {
  if (v === null || v === undefined) return false;
  if (typeof v === "boolean") return v;
  if (typeof v === "number") return v !== 0;
  if (typeof v === "string" || Array.isArray(v)) return v.length > 0;
  if (isDict(v)) return Object.keys(v).length > 0;
  return true;
}

/** Python's str() for the values a report holds. */
export function pyStr(v: unknown): string {
  if (v === null || v === undefined) return "None";
  if (typeof v === "boolean") return v ? "True" : "False";
  if (typeof v === "string") return v;
  if (typeof v === "number") return String(v);
  return JSON.stringify(v);
}

/** Python's ==: numbers and booleans compare as numbers; lists and dicts compare their contents. */
export function pyEq(a: unknown, b: unknown): boolean {
  if (a === undefined) a = null;
  if (b === undefined) b = null;
  if (isNum(a) && isNum(b)) return num(a) === num(b);
  if (Array.isArray(a) && Array.isArray(b)) return a.length === b.length && a.every((x, i) => pyEq(x, b[i]));
  if (isDict(a) && isDict(b)) {
    const keys = Object.keys(a);
    return keys.length === Object.keys(b).length && keys.every((k) => k in b && pyEq(a[k], b[k]));
  }
  return a === b;
}

function compare(a: unknown, b: unknown): number {
  if (isNum(a) && isNum(b)) return num(a) - num(b);
  if (typeof a === "string" && typeof b === "string") return a < b ? -1 : a > b ? 1 : 0;
  throw new TypeError(`'<' not supported between ${typeof a} and ${typeof b}`);
}

/** Iterate as Python does: a list's items, a string's characters, a dict's keys. */
function iterate(v: unknown): unknown[] {
  if (Array.isArray(v)) return v;
  if (typeof v === "string") return Array.from(v);
  if (isDict(v)) return Object.keys(v);
  throw new TypeError(`${typeof v} is not iterable`);
}

const MISSING = Symbol("missing");

export function resolve(path: string, job: unknown, item: unknown = null): unknown {
  if (path === "@") return item;
  let value: unknown = path.startsWith("$.") ? job : item;
  for (const part of path.slice(2).split(".")) {
    let next: unknown = MISSING;
    if (isDict(value)) next = part in value ? value[part] : MISSING;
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

function asDate(v: unknown): number {
  const text = pyStr(v);
  const found = /^(\d{4})-?(\d{2})-?(\d{2})$/.exec(text);
  if (found) {
    const [y, m, d] = found.slice(1).map(Number);
    const time = Date.UTC(y, m - 1, d);
    const back = new Date(time);
    if (back.getUTCFullYear() === y && back.getUTCMonth() === m - 1 && back.getUTCDate() === d) return time;
  }
  throw new ExpressionError(`Invalid isoformat string: '${text}'`);
}

// The server works out add, sub and mul together, so only numbers get through: "x" + "y" fails on the "-".
function arithmetic(op: string, a: unknown, b: unknown): number {
  if (!isNum(a) || !isNum(b)) throw new TypeError(`unsupported operand types for ${op}`);
  return op === "add" ? num(a) + num(b) : op === "sub" ? num(a) - num(b) : num(a) * num(b);
}

function pyRegex(pattern: string): RegExp {
  try {
    return new RegExp(pattern, "i");
  } catch (error) {
    throw new ExpressionError(`bad pattern: ${(error as Error).message}`);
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
        .map((x) => (field in x ? x[field] : null))
        .filter((v) => v !== null && v !== undefined);
      if (op === "sum") {
        return values.reduce((total: number, v) => {
          if (!isNum(v)) throw new TypeError("unsupported operand type for sum");
          return total + num(v);
        }, 0);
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
      const found = pyRegex(args[1] as string).exec(pyStr(truthy(value) ? value : ""));
      if (!found) return null;
      return found.length > 1 ? (found[1] ?? null) : found[0];
    }
    case "days_between": {
      const first = ev(args[0]);
      const second = ev(args[1]);
      if (!truthy(first) || !truthy(second)) return null;
      return Math.abs(Math.round((asDate(second) - asDate(first)) / 86_400_000));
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

/** The text in pieces of at most `limit` characters, as the server's classifier splits it. */
export function passages(text: string, limit = PASSAGE_CHARS): string[] {
  const pieces: string[] = [];
  for (const paragraph of text.split("\n").map((p) => p.trim())) {
    if (paragraph.length <= limit) {
      if (paragraph) pieces.push(paragraph);
      continue;
    }
    let run = "";
    for (const sentence of paragraph.split(/(?<=[.!?])\s+/)) {
      for (let i = 0; i < sentence.length; i += limit) {
        const cut = sentence.slice(i, i + limit);
        if (run && run.length + 1 + cut.length > limit) {
          pieces.push(run);
          run = "";
        }
        run = run ? `${run} ${cut}` : cut;
      }
    }
    pieces.push(run);
  }
  return pieces;
}

/** The server's phrase matcher: each listed phrase found in the text raises the probability of "yes". */
export function askPhrases(text: string, spec: Record<string, unknown>): Answer {
  const phrases = ((spec.phrases as unknown[]) ?? []).map(pyStr);
  const haystack = text.toLowerCase();
  const matched = phrases.filter((p) => haystack.includes(p.toLowerCase()));
  const probability = !haystack.trim() ? 0.02 : !matched.length ? 0.12 : Math.min(0.97, 0.55 + 0.15 * matched.length);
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

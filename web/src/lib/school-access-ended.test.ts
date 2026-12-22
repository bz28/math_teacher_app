// A teacher whose school is deactivated while their tab is open: the next
// teacher request's refusal must tell the app (onSchoolAccessEnded), so it
// swaps in the access-ended screen instead of showing an error inside the
// dialog that made the request. Any other 403 must not.
//   node --experimental-strip-types src/lib/school-access-ended.test.ts
import assert from "node:assert/strict";
import { beforeEach, test } from "node:test";

const store = new Map<string, string>();
(globalThis as unknown as { localStorage: Storage }).localStorage = {
  getItem: (k: string) => store.get(k) ?? null,
  setItem: (k: string, v: string) => void store.set(k, String(v)),
  removeItem: (k: string) => void store.delete(k),
  clear: () => store.clear(),
  key: (i: number) => [...store.keys()][i] ?? null,
  get length() {
    return store.size;
  },
} as Storage;
(globalThis as unknown as { window: unknown }).window = globalThis;
(globalThis as unknown as { addEventListener: unknown }).addEventListener = () => {};

let detail = "";
(globalThis as unknown as { fetch: unknown }).fetch = async (): Promise<Response> =>
  ({ status: 403, ok: false, json: async () => ({ detail }) }) as Response;

const { teacher, onSchoolAccessEnded, ApiError } = await import("./api.ts");

let endings = 0;
onSchoolAccessEnded(() => {
  endings++;
});

beforeEach(() => {
  endings = 0;
});

test("the school-access-ended refusal tells the app", async () => {
  detail = "Your school's Veradic access has ended. Contact your school administrator.";
  await assert.rejects(teacher.courses(), (e: unknown) => e instanceof ApiError && e.status === 403);
  assert.equal(endings, 1);
});

test("any other 403 doesn't", async () => {
  detail = "Teacher access required";
  await assert.rejects(teacher.courses(), (e: unknown) => e instanceof ApiError && e.status === 403);
  assert.equal(endings, 0);
});

test("so does the grades export, which fetches on its own", async () => {
  detail = "Your school's Veradic access has ended. Contact your school administrator.";
  await assert.rejects(teacher.exportGradesCSV("c1"), (e: unknown) => e instanceof ApiError && e.status === 403);
  assert.equal(endings, 1);
});

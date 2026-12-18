// Unit tests for the method-tag chips and the review page's method signal.
// Plain Node (>=22.6):
//   node --experimental-strip-types --test src/lib/method-tags.test.ts
import assert from "node:assert/strict";
import { describe, it } from "node:test";
import type { GradeBreakdownEntry, MethodCheck } from "./api.ts";
import {
  METHOD_REASON_TEXT,
  addableTypes,
  methodCheckLine,
  methodReviewReason,
  methodTagText,
  newMethodTag,
  parsePercent,
  submissionMethodReason,
  tagsForSave,
} from "./method-tags.ts";

const check = (followed: MethodCheck["followed"], evidence = "", type: MethodCheck["type"] = "no_solving"): MethodCheck => ({
  type, phrase: "without solving", followed, evidence,
});

const entry = (checks?: MethodCheck[] | null): GradeBreakdownEntry => ({
  problem_id: "p", score_status: "partial", percent: 50, confidence: 0.9, feedback: null,
  method_checks: checks,
});

describe("chip text", () => {
  it("names the type in plain words, then the question's words in quotes", () => {
    assert.equal(methodTagText({ type: "no_solving", phrase: "without actually dividing" }), "Without solving “without actually dividing”");
    assert.equal(methodTagText({ type: "required_method", phrase: "by elimination" }), "Required method “by elimination”");
    assert.equal(methodTagText({ type: "exact_form", phrase: "exact value" }), "Exact form “exact value”");
    assert.equal(methodTagText({ type: "show_prove", phrase: "Justify" }), "Show or prove “Justify”");
  });

  it("doesn't quote words that only repeat the label", () => {
    assert.equal(methodTagText({ type: "no_solving", phrase: "Without  solving" }), "Without solving");
  });

  it("drops empty quotes when a tag has no phrase", () => {
    assert.equal(methodTagText({ type: "show_prove", phrase: "  " }), "Show or prove");
  });
});

describe("+ Add", () => {
  it("a required method needs its wording; nothing is prefilled", () => {
    assert.equal(newMethodTag("required_method"), null);
    assert.equal(newMethodTag("required_method", "   "), null);
    assert.deepEqual(newMethodTag("required_method", "  by   graphing "), { type: "required_method", phrase: "by graphing" });
  });

  it("the other types stand on their own", () => {
    assert.deepEqual(newMethodTag("exact_form"), { type: "exact_form", phrase: "" });
  });

  it("offers each type the question doesn't have yet (one of each is kept)", () => {
    assert.deepEqual(addableTypes([]), ["no_solving", "required_method", "exact_form", "show_prove"]);
    assert.deepEqual(addableTypes([{ type: "no_solving" }, { type: "show_prove" }]), ["required_method", "exact_form"]);
  });

  it("saves the whole list without who found each", () => {
    assert.deepEqual(
      tagsForSave([{ type: "no_solving", phrase: "without solving", source: "keyword" } as never]),
      [{ type: "no_solving", phrase: "without solving" }],
    );
  });
});

describe("needs-review reason", () => {
  it("any no is not followed, over unclear", () => {
    assert.equal(methodReviewReason([check("unclear"), check("no", "", "exact_form")]), "not_followed");
    assert.equal(methodReviewReason([check("yes"), check("unclear", "", "exact_form")]), "unclear");
    assert.equal(methodReviewReason([check("yes")]), null);
    assert.equal(methodReviewReason(null), null);
  });

  it("over a submission: not followed anywhere wins, untagged problems say nothing", () => {
    assert.equal(submissionMethodReason([entry([check("unclear")]), entry(), entry([check("no")])]), "not_followed");
    assert.equal(submissionMethodReason([entry(null), entry([check("unclear")])]), "unclear");
    assert.equal(submissionMethodReason([entry(), entry([check("yes")])]), null);
    assert.equal(submissionMethodReason(null), null);
  });

  it("reads as the roster says it", () => {
    assert.equal(METHOD_REASON_TEXT.not_followed, "Method not followed");
    assert.equal(METHOD_REASON_TEXT.unclear, "Method unclear");
  });
});

describe("ledger line", () => {
  it("one line per check that isn't a yes", () => {
    assert.equal(methodCheckLine(check("no", "Substituted x = 2 into both sides.")), "Method: without solving: not followed: Substituted x = 2 into both sides.");
    assert.equal(methodCheckLine(check("unclear", "", "exact_form")), "Method: exact form: unclear");
    assert.equal(methodCheckLine(check("yes", "Compared slopes.")), null);
  });
});

describe("class method costs", () => {
  it("a whole 0–100", () => {
    assert.equal(parsePercent(" 50 "), 50);
    assert.equal(parsePercent("0"), 0);
    assert.equal(parsePercent("100"), 100);
    assert.equal(parsePercent("101"), null);
    assert.equal(parsePercent("12.5"), null);
    assert.equal(parsePercent("-5"), null);
    assert.equal(parsePercent(""), null);
  });
});

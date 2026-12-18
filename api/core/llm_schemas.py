"""Anthropic tool-use schemas for structured LLM responses.

Each schema is a tool definition dict passed to client.messages.create(tools=[...]).
The API returns a tool_use content block with properly serialized JSON — no
markdown fencing or manual JSON parsing needed.
"""

import copy
from typing import Any

from api.core.checklist_points import MAX_CHECKLIST_ITEMS

ToolSchema = dict[str, Any]

# ---------------------------------------------------------------------------
# Geometry figure (shared across question generation, regeneration, and
# step-decomposition schemas). Mirrors api/core/geometry/dsl.py.
# Discriminator: `shape` ∈ {triangle, circle, polygon}. The LLM picks the variant
# based on the problem. Extending to new shapes is additive — append a
# new branch to _FIGURE_SCHEMA's anyOf without touching consumers.
# ---------------------------------------------------------------------------

_TRIANGLE_FIGURE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "description": (
        "Triangle figure. Use for problems involving triangles with "
        "given sides/angles, Pythagorean / right-triangle trig, "
        "congruence, or similarity."
    ),
    "properties": {
        "type": {"type": "string", "enum": ["geometry"]},
        "shape": {"type": "string", "enum": ["triangle"]},
        "vertices": {
            "type": "array",
            "items": {"type": "string"},
            "minItems": 3,
            "maxItems": 3,
            "description": "Three distinct single-character names, e.g. ['A', 'B', 'C'].",
        },
        "side_lengths": {
            "type": "object",
            "description": (
                "Lengths keyed by two-vertex edge identifiers ('AB', "
                "'BC', etc.). Pick ONE ordering per edge — don't emit "
                "both 'AB' and 'BA'."
            ),
            "additionalProperties": {"type": "number"},
        },
        "angles": {
            "type": "object",
            "description": (
                "Non-right angle measures in degrees, keyed by vertex "
                "name. For 90° angles use right_angle_at instead — it "
                "also draws the marker."
            ),
            "additionalProperties": {"type": "number"},
        },
        "right_angle_at": {
            "type": "array",
            "items": {"type": "string"},
            "description": (
                "Vertex names where the triangle has a right angle. "
                "At most one entry — triangles can't have multiple "
                "right angles."
            ),
        },
        "side_labels": {
            "type": "object",
            "description": (
                "Text shown next to each edge (the number or variable "
                "students see on the diagram, e.g. '3' or 'c'). Keyed "
                "like side_lengths. Omit a label to leave the side "
                "unlabeled in the rendered figure."
            ),
            "additionalProperties": {"type": "string"},
        },
        "angle_labels": {
            "type": "object",
            "description": (
                "Text shown at each vertex's angle (e.g. '60°' or "
                "'θ'). Keyed by vertex name."
            ),
            "additionalProperties": {"type": "string"},
        },
        "vertex_labels": {
            "type": "object",
            "description": (
                "Override the displayed vertex name (default is the "
                "vertex's key from `vertices`). Keyed by vertex name."
            ),
            "additionalProperties": {"type": "string"},
        },
        # Compound annotations — overlay circles whose geometry is
        # derived from the triangle's own constraints. Use these
        # instead of emitting a separate CircleFigure when the
        # problem says "circle inscribed in a triangle" or "triangle
        # inscribed in a circle" — the renderer computes the center
        # + radius from the triangle so the two stay consistent.
        "inscribed_circle": {
            "type": "object",
            "description": (
                "Draws the INCIRCLE (the circle inscribed inside the "
                "triangle, tangent to all three sides). Use this for "
                "AMC-style 'find the inradius' problems. Renderer "
                "computes center + radius from the triangle's "
                "geometry — you just opt in by setting this field."
            ),
            "properties": {
                "show_center": {
                    "type": "boolean",
                    "description": "Mark the incenter with a labeled dot.",
                },
                "center_label": {
                    "type": "string",
                    "description": "Label for the incenter (default 'O').",
                },
                "radius_label": {
                    "type": "string",
                    "description": (
                        "When set, draws a labeled radius from the "
                        "incenter to one of the tangent points."
                    ),
                },
                "show_tangent_points": {
                    "type": "boolean",
                    "description": "Mark the three points where the incircle touches each side.",
                },
            },
        },
        "circumscribed_circle": {
            "type": "object",
            "description": (
                "Draws the CIRCUMCIRCLE (the circle passing through "
                "all three vertices). Use this for 'triangle "
                "inscribed in a circle' setups."
            ),
            "properties": {
                "show_center": {
                    "type": "boolean",
                    "description": "Mark the circumcenter with a labeled dot.",
                },
                "center_label": {
                    "type": "string",
                    "description": "Label for the circumcenter (default 'O').",
                },
                "radius_label": {
                    "type": "string",
                    "description": (
                        "When set, draws a labeled radius from the "
                        "circumcenter to the first vertex."
                    ),
                },
            },
        },
    },
    "required": ["type", "shape", "vertices"],
}


_CIRCLE_LINE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "description": (
        "One line that helps locate an external point. Set EXACTLY ONE "
        "of: tangent_at (the tangent to the circle at that on-circle "
        "point) or secant_through (the line through two on-circle points)."
    ),
    "properties": {
        "tangent_at": {
            "type": "string",
            "description": "Name of the on-circle point the tangent line touches.",
        },
        "secant_through": {
            "type": "array",
            "items": {"type": "string"},
            "description": (
                "Exactly two on-circle point names the secant line passes through."
            ),
        },
    },
}


_CIRCLE_FIGURE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "description": (
        "Circle figure. Use for problems involving circles, chords, "
        "tangents, inscribed/central angles, or arcs. Each named "
        "point sits on the circumference at the angle you specify. For a "
        "point OUTSIDE the circle (tangent–secant, two-secant / power of "
        "a point, two-tangent setups), use `external_points` rather than "
        "faking it with a chord."
    ),
    "properties": {
        "type": {"type": "string", "enum": ["geometry"]},
        "shape": {"type": "string", "enum": ["circle"]},
        "radius": {
            "type": "number",
            "description": "Circle radius. Strictly positive.",
        },
        "center_label": {
            "type": "string",
            "description": "Label for the center point (default 'O').",
        },
        "show_center": {
            "type": "boolean",
            "description": (
                "When true, draws a small dot + label at the center. "
                "Use this when the center is referenced in the problem."
            ),
        },
        "points": {
            "type": "object",
            "description": (
                "Named points on the circumference, keyed by name "
                "(single character), valued by angle in degrees "
                "(counter-clockwise from the positive x-axis). For "
                "example, {\"A\": 30, \"B\": 150, \"C\": 270}."
            ),
            "additionalProperties": {"type": "number"},
        },
        "chords": {
            "type": "array",
            "items": {"type": "string"},
            "description": (
                "Two-character chord identifiers referencing named "
                "points (e.g. 'AB'). Renderer draws a straight "
                "segment. Don't emit both 'AB' and 'BA' — same edge."
            ),
        },
        "radius_label": {
            "type": "string",
            "description": (
                "When set, draws a labeled radius from the center to "
                "the FIRST named point (e.g. label 'r' or '5')."
            ),
        },
        "chord_labels": {
            "type": "object",
            "description": "Text shown on each chord, keyed like chords.",
            "additionalProperties": {"type": "string"},
        },
        "point_labels": {
            "type": "object",
            "description": (
                "Override the displayed name of a point (default is "
                "the key from `points`). Keyed by point name."
            ),
            "additionalProperties": {"type": "string"},
        },
        "external_points": {
            "type": "object",
            "description": (
                "Points OUTSIDE the circle — the right way to draw "
                "tangent–secant, secant–secant (power of a point), and "
                "two-tangent figures. Keyed by name; each is the "
                "INTERSECTION of two lines (line1, line2). The renderer "
                "computes the position and draws the tangent/secant "
                "segments to the circle, so you never supply coordinates "
                "— you only name the on-circle points. Example, a "
                "tangent–secant from external point P (tangent at T, "
                "secant through A and B): {\"P\": {\"line1\": "
                "{\"tangent_at\": \"T\"}, \"line2\": {\"secant_through\": "
                "[\"A\", \"B\"]}}}. The two lines MUST meet outside the "
                "circle, so spread the on-circle points out (well-"
                "separated chords / tangent points) rather than placing "
                "them so the lines run nearly parallel. For TWO SECANTS "
                "from P: put the two NEAR points (the ones closer to P) "
                "close together on the arc facing P, and the two FAR "
                "points close together on the opposite arc — e.g. near "
                "points around 30° and 330°, far points around 100° and "
                "260°, which makes both secants converge to P out to the "
                "right. Parallel chords (both near horizontal) never meet."
            ),
            "additionalProperties": {
                "type": "object",
                "properties": {
                    "line1": _CIRCLE_LINE_SCHEMA,
                    "line2": _CIRCLE_LINE_SCHEMA,
                    "label": {
                        "type": "string",
                        "description": "Display label for the point (default the key).",
                    },
                },
                "required": ["line1", "line2"],
            },
        },
    },
    "required": ["type", "shape", "radius"],
}


_POLYGON_FIGURE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "description": (
        "Polygon (square, pentagon, hexagon, n-gon — anything with "
        "4+ sides). For triangles use shape='triangle' (the triangle "
        "schema has the full constraint solver). Two modes: regular "
        "(set n_sides + side_length) or irregular (set "
        "vertex_positions as an explicit list of [x, y] pairs)."
    ),
    "properties": {
        "type": {"type": "string", "enum": ["geometry"]},
        "shape": {"type": "string", "enum": ["polygon"]},
        "n_sides": {
            "type": "integer",
            "description": (
                "REGULAR mode: number of sides (4-20). Vertices "
                "auto-place evenly on a circumscribed circle. Mutually "
                "exclusive with vertex_positions."
            ),
        },
        "side_length": {
            "type": "number",
            "description": (
                "REGULAR mode only: side length. Defaults to 1; the "
                "renderer auto-scales the figure to the container, so "
                "proportions are what matter, not absolute values."
            ),
        },
        "vertex_positions": {
            "type": "array",
            "items": {
                "type": "array",
                "items": {"type": "number"},
                "minItems": 2,
                "maxItems": 2,
            },
            "description": (
                "IRREGULAR mode: explicit list of [x, y] vertex "
                "positions in drawing order (vertices are connected "
                "in sequence, last back to first). Mutually exclusive "
                "with n_sides."
            ),
        },
        "vertex_names": {
            "type": "array",
            "items": {"type": "string"},
            "description": (
                "Override default vertex names (A, B, C, D, ...). "
                "Must have the same length as n_sides or "
                "vertex_positions."
            ),
        },
        "side_labels": {
            "type": "object",
            "description": (
                "Text shown on each edge. Keyed by two-character "
                "vertex pair (e.g. 'AB')."
            ),
            "additionalProperties": {"type": "string"},
        },
        "angle_labels": {
            "type": "object",
            "description": "Text shown at each vertex's angle. Keyed by vertex name.",
            "additionalProperties": {"type": "string"},
        },
    },
    "required": ["type", "shape"],
}


# Discriminated union over supported shapes — LLM picks the variant
# that matches the problem.
_TRIANGLE_FIGURE_SCHEMA["properties"]["shape"]["description"] = (
    "Always 'triangle' for this branch. Use shape='circle' for circles "
    "or shape='polygon' for 4+-sided shapes."
)
_CIRCLE_FIGURE_SCHEMA["properties"]["shape"]["description"] = (
    "Always 'circle' for this branch. Use shape='triangle' or "
    "shape='polygon' for line-segment shapes."
)
_POLYGON_FIGURE_SCHEMA["properties"]["shape"]["description"] = (
    "Always 'polygon' for this branch. Use shape='triangle' for "
    "3-vertex shapes (has the full constraint solver)."
)

_FIGURE_SCHEMA: dict[str, Any] = {
    "description": (
        "Geometric figure for this problem (or this step). OMIT this "
        "field unless the problem / step genuinely needs a diagram. "
        "Don't emit a figure spec just to decorate algebra or word "
        "problems where the prose carries full meaning. Pick the "
        "variant whose `shape` matches the problem: 'triangle', "
        "'circle', or 'polygon'."
    ),
    "anyOf": [
        _TRIANGLE_FIGURE_SCHEMA,
        _CIRCLE_FIGURE_SCHEMA,
        _POLYGON_FIGURE_SCHEMA,
    ],
}


# Construction figure (api/core/geometry/dsl.py ConstructionFigure): named
# points at exact coordinates plus what to draw and mark. Code draws it and
# checks it against the problem (api/core/geometry/figure_check.py). The
# generation, regenerate and workshop-chat schemas below take it in place of
# the shape forms above (those still validate figures already stored).
_POINT_PAIR = "Two point names run together, e.g. 'AC' or \"A'C'\"."
_ANGLE_REF = "Three point names 'XVY': the angle at V between rays VX and VY."
_ARC_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "center": {"type": "string"},
        "endpoints": {"type": "array", "items": {"type": "string"}, "minItems": 2, "maxItems": 2},
    },
    "required": ["center", "endpoints"],
}
_CONSTRUCTION_FIGURE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "description": (
        "A figure built from named points at exact coordinates. Code draws it "
        "and checks it against the problem, so coordinates must make every "
        "given (and the statement to prove) exactly true."
    ),
    "properties": {
        "type": {"type": "string", "enum": ["geometry"]},
        "shape": {"type": "string", "enum": ["construction"]},
        "points": {
            "type": "object",
            "description": (
                "Point name -> [x, y] (x right, y up). Use the problem's names. A "
                "helper point needed only to place a line gets a name starting "
                "with '_' then lowercase letters or digits (e.g. '_p1'); it is never drawn or labelled."
            ),
            "additionalProperties": {"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 2},
        },
        "segments": {"type": "array", "items": {"type": "string"}, "description": f"Segments to draw. {_POINT_PAIR}"},
        "rays": {"type": "array", "items": {"type": "string"}, "description": "Rays: 'OA' = from O through A."},
        "lines": {
            "type": "array",
            "description": "Full lines through two points; set `name` for a named line (p, q, t, ell_1).",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "through": {"type": "array", "items": {"type": "string"}, "minItems": 2, "maxItems": 2},
                },
                "required": ["through"],
            },
        },
        "circles": {
            "type": "array",
            "description": "Circles by center and EITHER radius OR a point they pass through.",
            "items": {
                "type": "object",
                "properties": {
                    "center": {"type": "string"},
                    "radius": {"type": "number"},
                    "through": {"type": "string"},
                },
                "required": ["center"],
            },
        },
        "arcs": {
            "type": "array",
            "items": _ARC_SCHEMA,
            "description": "Minor arcs of the circle about `center` between two points on it.",
        },
        "sectors": {"type": "array", "items": _ARC_SCHEMA, "description": "Minor sectors (outlined, lightly filled)."},
        "shaded": {
            "type": "array",
            "description": "Lightly shaded regions: a polygon by its corner points, or a sector.",
            "items": {
                "type": "object",
                "properties": {"polygon": {"type": "array", "items": {"type": "string"}}, "sector": _ARC_SCHEMA},
            },
        },
        "tick_groups": {
            "type": "array",
            "items": {"type": "array", "items": {"type": "string"}, "minItems": 2},
            "description": "Groups of congruent segments; the first group gets 1 tick, the second 2, ...",
        },
        "arc_groups": {
            "type": "array",
            "items": {"type": "array", "items": {"type": "string"}, "minItems": 2},
            "description": f"Groups of congruent angles; first group 1 arc, second 2, ... {_ANGLE_REF}",
        },
        "right_angles": {
            "type": "array",
            "items": {"type": "string"},
            "description": f"Right-angle boxes. {_ANGLE_REF}",
        },
        "parallel_groups": {
            "type": "array",
            "items": {"type": "array", "items": {"type": "string"}, "minItems": 2},
            "description": "Groups of parallel segments (or line names); first group 1 arrow, second 2, ...",
        },
        "angle_labels": {
            "type": "object",
            "additionalProperties": {"type": "string"},
            "description": f"Angle -> label text ('1', 'x', '40°'). Keys: {_ANGLE_REF}",
        },
        "side_labels": {
            "type": "object",
            "additionalProperties": {"type": "string"},
            "description": f"Segment -> label text ('12', 'x'). Keys: {_POINT_PAIR}",
        },
    },
    "required": ["type", "shape", "points", "segments"],
}


def _with_construction_figures(node: Any) -> Any:
    """A copy of a tool schema with every figure_spec slot switched from
    the shape forms to the construction form."""
    if node is _FIGURE_SCHEMA:
        return _CONSTRUCTION_FIGURE_SCHEMA
    if isinstance(node, dict):
        return {k: _with_construction_figures(v) for k, v in node.items()}
    if isinstance(node, list):
        return [_with_construction_figures(v) for v in node]
    return node


# ---------------------------------------------------------------------------
# Practice
# ---------------------------------------------------------------------------

DISTRACTOR_SCHEMA: ToolSchema = {
    "name": "return_distractors",
    "description": "Return 3 plausible but wrong answers for a multiple-choice question.",
    "input_schema": {
        "type": "object",
        "properties": {
            "distractors": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Exactly 3 wrong answers that target common student mistakes.",
            },
        },
        "required": ["distractors"],
        "additionalProperties": False,
    },
}

PRACTICE_GENERATE_SCHEMA: ToolSchema = {
    "name": "return_problems",
    "description": "Return a list of generated practice problems.",
    "input_schema": {
        "type": "object",
        "properties": {
            "problems": {
                "type": "array",
                "items": {"type": "string"},
                "description": "List of problem text strings.",
            },
        },
        "required": ["problems"],
        "additionalProperties": False,
    },
}

# ---------------------------------------------------------------------------
# Tutor
# ---------------------------------------------------------------------------

FEEDBACK_SCHEMA: ToolSchema = {
    "name": "return_feedback",
    "description": "Return tutoring feedback to the student.",
    "input_schema": {
        "type": "object",
        "properties": {
            "feedback": {
                "type": "string",
                "description": "The helpful response to the student's question.",
            },
        },
        "required": ["feedback"],
        "additionalProperties": False,
    },
}

ANSWER_EQUIVALENCE_SCHEMA: ToolSchema = {
    "name": "return_equivalence",
    "description": "Return whether the student's answer is equivalent to the correct answer.",
    "input_schema": {
        "type": "object",
        "properties": {
            "is_correct": {
                "type": "boolean",
                "description": "True if the student's answer is equivalent to the correct answer.",
            },
        },
        "required": ["is_correct"],
        "additionalProperties": False,
    },
}

# ---------------------------------------------------------------------------
# Judge
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Step decomposition
# ---------------------------------------------------------------------------

DECOMPOSITION_SCHEMA: ToolSchema = {
    "name": "return_decomposition",
    "description": "Return a step-by-step decomposition of a problem.",
    "input_schema": {
        "type": "object",
        "properties": {
            "steps": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "title": {"type": "string", "description": "Short 2-5 word heading."},
                        "description": {"type": "string", "description": "Full explanation of the step."},
                        # Per-step figure for geometry problems where
                        # the construction evolves (e.g. "drop an
                        # altitude from B to AC" is best shown, not
                        # described). OMIT for non-geometry steps —
                        # don't decorate algebra walkthroughs.
                        "figure_spec": _FIGURE_SCHEMA,
                    },
                    "required": ["title", "description"],
                    "additionalProperties": False,
                },
                "description": "Ordered list of solution steps.",
            },
            "final_answer": {
                "type": "string",
                "description": (
                    "The final simplified answer, formatted as LaTeX using $...$ "
                    "or $$...$$ delimiters. Use single backslashes for LaTeX "
                    "commands (e.g. \\begin{pmatrix}, \\frac, \\sqrt) — do NOT "
                    "double-escape. Example: '$H = \\begin{pmatrix} 1 & 2 \\\\ "
                    "3 & 4 \\end{pmatrix}$'"
                ),
            },
            "answer_type": {
                "type": "string",
                "enum": ["text", "diagram"],
                "description": "Whether the answer is text or a diagram.",
            },
        },
        "required": ["steps", "final_answer", "answer_type"],
        "additionalProperties": False,
    },
}

# ---------------------------------------------------------------------------
# Unit suggestions
# ---------------------------------------------------------------------------

UNIT_SUGGESTIONS_SCHEMA: ToolSchema = {
    "name": "return_suggestions",
    "description": "Return unit classification suggestions for documents.",
    "input_schema": {
        "type": "object",
        "properties": {
            "suggestions": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "filename": {"type": "string"},
                        "suggested_unit": {"type": "string"},
                        "is_new": {"type": "boolean"},
                        "confidence": {"type": "number"},
                    },
                    "required": ["filename", "suggested_unit", "is_new", "confidence"],
                    "additionalProperties": False,
                },
            },
        },
        "required": ["suggestions"],
        "additionalProperties": False,
    },
}

# A question's method tags (api/core/method_requirements.py): the four
# fixed types, each with the question's own wording. Shared by the
# classifier and by the calls that write or read a question, which tag it
# for free (GENERATE_QUESTIONS_SCHEMA, REGENERATE_QA_SCHEMA).
_METHOD_REQUIREMENTS_PROPERTY: dict[str, Any] = {
    "type": "array",
    "description": (
        "How the question restricts the way it must be answered, from a fixed menu. "
        "no_solving: forbids working it out ('without solving', 'by inspection'). "
        "required_method: requires a specific method or theorem ('by elimination', "
        "'using slopes'); never graphing or a free choice. exact_form: the answer must "
        "be in a stated exact or simplified form ('exact value', 'in terms of π'). "
        "show_prove: asks for a proof or justification ('prove', 'show that', "
        "'justify'). Each type at most once; empty when nothing restricts it."
    ),
    "items": {
        "type": "object",
        "properties": {
            "type": {
                "type": "string",
                "enum": ["no_solving", "required_method", "exact_form", "show_prove"],
            },
            "phrase": {
                "type": "string",
                "description": "The question's own words that make the restriction, copied exactly.",
            },
        },
        "required": ["type", "phrase"],
        "additionalProperties": False,
    },
}


# ---------------------------------------------------------------------------
# Assignment generation
# ---------------------------------------------------------------------------

GENERATE_QUESTIONS_SCHEMA: ToolSchema = {
    "name": "return_questions",
    "description": "Return generated assignment questions.",
    "input_schema": {
        "type": "object",
        "properties": {
            "questions": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "title": {
                            "type": "string",
                            "description": (
                                "Short 3-7 word concept label that captures what "
                                "this question is about, in plain English. e.g. "
                                "'Basketball arc — find time at 24 ft', 'Vertex "
                                "form of 2x² − 8x + 5', 'Factoring trinomials'. "
                                "No LaTeX. Max 80 chars."
                            ),
                        },
                        "text": {"type": "string", "description": "The question text."},
                        "difficulty": {
                            "type": "string",
                            "enum": ["easy", "medium", "hard"],
                            "description": (
                                "Label per the difficulty calibration in the "
                                "system prompt — easy/medium/hard relative to "
                                "this course's student level."
                            ),
                        },
                        "requires_drawing": {
                            "type": "boolean",
                            "description": (
                                "True if this question asks the STUDENT to produce a "
                                "drawing: a graph, plot, sketch, number line, diagram, "
                                "data display, or construction. False for a printed "
                                "figure the student only reads, a multiple-choice "
                                "'which graph', a negated or optional drawing, or 'draw' "
                                "meaning something else (draw a card)."
                            ),
                        },
                        "method_requirements": _METHOD_REQUIREMENTS_PROPERTY,
                        "figure_spec": _FIGURE_SCHEMA,
                    },
                    "required": ["title", "text", "difficulty", "requires_drawing", "method_requirements"],
                    "additionalProperties": False,
                },
            },
        },
        "required": ["questions"],
        "additionalProperties": False,
    },
}

# Workshop chat reply: a conversational response plus an OPTIONAL scoped
# proposal. Each proposal field is null when unchanged so the frontend
# only highlights / accepts the actual deltas. Used by the question bank
# workshop chat (see api/core/question_bank_chat.py).
BANK_CHAT_REPLY_SCHEMA: ToolSchema = {
    "name": "return_chat_reply",
    "description": (
        "Reply to the teacher's chat message about a question. Optionally "
        "include a scoped proposal of changes — set fields to null when "
        "they should remain unchanged. Return proposal=null when the "
        "teacher is just asking a question and no edit is needed."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "reply": {
                "type": "string",
                "description": (
                    "Conversational response to the teacher. Keep it short "
                    "(1-3 sentences). Acknowledge the request, mention what "
                    "you changed, or answer the question."
                ),
            },
            "proposal": {
                "type": ["object", "null"],
                "description": (
                    "Scoped revision. Null when no edit is needed. When "
                    "present, set fields to null when they should remain "
                    "unchanged from the current state — only include fields "
                    "the teacher actually wants changed."
                ),
                "properties": {
                    "question": {
                        "type": ["string", "null"],
                        "description": "New question text, or null to leave unchanged.",
                    },
                    "solution_steps": {
                        "type": ["array", "null"],
                        "items": {
                            "type": "object",
                            "properties": {
                                "title": {"type": "string"},
                                "description": {"type": "string"},
                                # Each step can carry its own geometry
                                # figure — see _FIGURE_SCHEMA for the
                                # full shape (triangle or circle).
                                "figure_spec": _FIGURE_SCHEMA,
                            },
                            "required": ["title", "description"],
                            "additionalProperties": False,
                        },
                        "description": "New solution steps, or null to leave unchanged.",
                    },
                    "final_answer": {
                        "type": ["string", "null"],
                        "description": "New final answer, or null to leave unchanged.",
                    },
                    # Top-level figure on the question itself. Same
                    # DSL as everywhere else; omit when the question
                    # doesn't need a diagram (or to leave the existing
                    # one unchanged).
                    "figure_spec": _FIGURE_SCHEMA,
                },
                "additionalProperties": False,
            },
        },
        "required": ["reply", "proposal"],
        "additionalProperties": False,
    },
}

# Combined question + worked solution in a single tool call. Used for
# question bank regeneration so we don't pay for two round-trips when
# revising one question.
REGENERATE_QA_SCHEMA: ToolSchema = {
    "name": "return_question_with_solution",
    "description": "Return a single question with its worked step-by-step solution and final answer.",
    "input_schema": {
        "type": "object",
        "properties": {
            "title": {
                "type": "string",
                "description": (
                    "Short 3-7 word concept label that captures what this "
                    "question is about, in plain English. No LaTeX. Max 80 chars."
                ),
            },
            "question": {
                "type": "string",
                "description": "The full question text. Use LaTeX with $ delimiters for math.",
            },
            "solution_steps": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "title": {"type": "string", "description": "Short 2-5 word heading."},
                        "description": {"type": "string", "description": "Full explanation of the step."},
                        # Per-step figure (only for geometry steps
                        # where the construction is what matters).
                        "figure_spec": _FIGURE_SCHEMA,
                    },
                    "required": ["title", "description"],
                    "additionalProperties": False,
                },
                "description": "Ordered list of solution steps.",
            },
            "final_answer": {
                "type": "string",
                "description": (
                    "The final simplified answer, LaTeX-formatted with $ delimiters. "
                    "Use single backslashes for LaTeX commands."
                ),
            },
            "requires_drawing": {
                "type": "boolean",
                "description": (
                    "True if this question asks the STUDENT to produce a "
                    "drawing: a graph, plot, sketch, number line, diagram, "
                    "data display, or construction. False for a printed "
                    "figure the student only reads, a multiple-choice "
                    "'which graph', a negated or optional drawing, or 'draw' "
                    "meaning something else (draw a card)."
                ),
            },
            "method_requirements": _METHOD_REQUIREMENTS_PROPERTY,
            "figure_spec": _FIGURE_SCHEMA,
        },
        "required": [
            "title", "question", "solution_steps", "final_answer", "requires_drawing",
            "method_requirements",
        ],
        "additionalProperties": False,
    },
}

# ---------------------------------------------------------------------------
# Image extraction
# ---------------------------------------------------------------------------

IMAGE_EXTRACT_SCHEMA: ToolSchema = {
    "name": "return_extracted_problems",
    "description": "Return problems extracted from an image.",
    "input_schema": {
        "type": "object",
        "properties": {
            "problems": {
                "type": "array",
                "items": {"type": "string"},
                "description": "List of extracted problem texts.",
            },
            "confidence": {
                "type": "string",
                "enum": ["high", "medium", "low"],
                "description": "Confidence in the extraction quality.",
            },
        },
        "required": ["problems", "confidence"],
        "additionalProperties": False,
    },
}

# ---------------------------------------------------------------------------
# Work diagnosis
# ---------------------------------------------------------------------------

WORK_DIAGNOSIS_SCHEMA: ToolSchema = {
    "name": "return_diagnosis",
    "description": "Return analysis of student's handwritten work.",
    "input_schema": {
        "type": "object",
        "properties": {
            "steps": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "step_description": {"type": "string"},
                        "status": {
                            "type": "string",
                            "enum": ["correct", "error", "skipped", "suboptimal", "unclear"],
                        },
                        "student_work": {"type": "string"},
                        "feedback": {"type": "string"},
                    },
                    "required": ["step_description", "status", "student_work", "feedback"],
                    "additionalProperties": False,
                },
            },
            "summary": {"type": "string", "description": "One-line teaser for summary screen."},
            "has_issues": {"type": "boolean"},
            "overall_feedback": {"type": "string", "description": "Brief overall assessment."},
        },
        "required": ["steps", "summary", "has_issues", "overall_feedback"],
        "additionalProperties": False,
    },
}

# ---------------------------------------------------------------------------
# Integrity checker
# ---------------------------------------------------------------------------

INTEGRITY_EXTRACT_SCHEMA: ToolSchema = {
    "name": "return_extraction",
    "description": "Return the structured extraction of the student's handwritten work.",
    "input_schema": {
        "type": "object",
        "properties": {
            "steps": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "step_num": {"type": "integer"},
                        "problem_position": {
                            "type": ["integer", "null"],
                            "description": (
                                "1-based position of the problem this step "
                                "belongs to, matching the problem list "
                                "provided in the user message. Null when "
                                "the step can't be confidently attributed "
                                "to any one problem (scratch work, notes, "
                                "work spanning multiple problems)."
                            ),
                        },
                        "latex": {"type": "string", "description": "LaTeX representation of this step."},
                        "plain_english": {
                            "type": "string",
                            "description": "Plain-language description of what the student did.",
                        },
                        "page_index": {
                            "type": ["integer", "null"],
                            "description": (
                                "1-based page this step was written on — "
                                "the N from the '--- Page N of M ---' "
                                "marker directly above the image it came "
                                "from. Null if you can't tell."
                            ),
                        },
                    },
                    # `page_index` is deliberately NOT required. It is a
                    # nice-to-have marker, and this call has a documented
                    # history of losing an entire extraction to
                    # `max_tokens` (see integrity_ai). Forcing
                    # `"page_index": null` onto every unattributable item
                    # spends output tokens against that ceiling for
                    # nothing — the reader treats absent and null alike.
                    "required": [
                        "step_num", "problem_position", "latex", "plain_english",
                    ],
                    "additionalProperties": False,
                },
                "description": "Ordered list of work steps the student wrote, from top to bottom of the page.",
            },
            "final_answers": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "problem_position": {
                            "type": "integer",
                            "description": "1-based position of the problem this answer is for.",
                        },
                        "answer_latex": {
                            "type": "string",
                            "description": (
                                "LaTeX representation of the final answer "
                                "(empty string if the student wrote prose)."
                            ),
                        },
                        "answer_plain": {
                            "type": "string",
                            "description": (
                                "Plain-language version of the final answer. "
                                "Empty string if only LaTeX is meaningful."
                            ),
                        },
                        "page_index": {
                            "type": ["integer", "null"],
                            "description": (
                                "1-based page this answer was written on — "
                                "the N from the '--- Page N of M ---' "
                                "marker directly above the image it came "
                                "from. Null if you can't tell."
                            ),
                        },
                    },
                    # Optional for the same reason as on steps, above.
                    "required": [
                        "problem_position", "answer_latex", "answer_plain",
                    ],
                    "additionalProperties": False,
                },
                "description": (
                    "One entry per problem that has a discernible final "
                    "answer on the page, in problem order. Omit problems "
                    "the student didn't answer (or where the final answer "
                    "wasn't separable from the work). The grader reads "
                    "these as the authoritative per-problem answers."
                ),
            },
            # Drawings are work too. Text-only steps lose them entirely —
            # a one-line squiggle and two properly plotted lines both used
            # to reach the grader as "student drew a graph" (when they
            # reached it at all). This channel carries what was actually
            # drawn, and an explicit "nothing drawn" for problems that
            # asked for one, so the grader never has to infer a drawing
            # from the algebra beside it.
            "visual_work": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "problem_position": {
                            "type": ["integer", "null"],
                            "description": "1-based problem this drawing belongs to; null if unclear.",
                        },
                        "kind": {
                            "type": "string",
                            "enum": ["graph", "number_line", "diagram", "table", "sketch", "other"],
                            "description": "What sort of drawing it is.",
                        },
                        "present": {
                            "type": "boolean",
                            "description": (
                                "True when the student actually drew something for "
                                "this problem. False for an entry that records a "
                                "MISSING drawing on a problem whose statement asked "
                                "for one (graph / sketch / draw / plot / shade)."
                            ),
                        },
                        "description": {
                            "type": "string",
                            "description": (
                                "What is on the page, concretely: which lines or "
                                "curves are drawn (by what they look like; an "
                                "equation only if the student wrote it beside the "
                                "line), labeled points, axes and scale, shading, "
                                "arrows, table headings. Empty when present is false."
                            ),
                        },
                        "plotted_elements": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": (
                                "One entry per distinct line / curve / object that is "
                                "ACTUALLY DRAWN, each described by features you can see "
                                "on the page: its direction, where it crosses the axes, "
                                "its endpoints, its style (e.g. \"line rising left-to-"
                                "right, crossing the y-axis just below the origin\"). "
                                "Trace each stroke; do not add an element because the "
                                "problem or the algebra implies it should exist. Empty "
                                "for a table or an unplotted figure."
                            ),
                        },
                        "labeled_points": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Points the student labeled on the drawing, e.g. \"(2, 3)\".",
                        },
                        "answer_on_drawing": {
                            "type": ["string", "null"],
                            "description": (
                                "An answer that exists ONLY on the drawing — an "
                                "intersection the student marked, a shaded solution "
                                "region, a circled value on a number line — in LaTeX "
                                "or plain text. Null when the drawing carries no answer."
                            ),
                        },
                        "page_index": {
                            "type": ["integer", "null"],
                            "description": "1-based page the drawing is on, as for steps.",
                        },
                        "bbox": {
                            "type": ["object", "null"],
                            "description": (
                                "Where the drawing sits on its page, as fractions of the "
                                "page's width and height (0 = left/top, 1 = right/bottom). "
                                "Generous is fine — it is used to crop and zoom for a "
                                "second look. Null when present is false."
                            ),
                            "properties": {
                                "x0": {"type": "number"}, "y0": {"type": "number"},
                                "x1": {"type": "number"}, "y1": {"type": "number"},
                            },
                            "required": ["x0", "y0", "x1", "y1"],
                            "additionalProperties": False,
                        },
                    },
                    "required": [
                        "problem_position", "kind", "present", "description",
                        "plotted_elements", "labeled_points", "answer_on_drawing",
                        "page_index", "bbox",
                    ],
                    "additionalProperties": False,
                },
                "description": (
                    "One entry per drawing the student made (graph, number line, "
                    "diagram, table, sketch), plus one present=false entry for "
                    "each problem that asked the student to draw something and "
                    "has no drawing. Empty when the submission has no drawings "
                    "and no problem asked for one."
                ),
            },
            "confidence": {
                "type": "number",
                "description": (
                    "0.0 to 1.0 — how confident you are that the extraction "
                    "is accurate. Below 0.3 means the handwriting is unreadable."
                ),
            },
        },
        "required": ["steps", "final_answers", "visual_work", "confidence"],
        "additionalProperties": False,
    },
}

# The second look at one drawing, cropped and enlarged. Deliberately knows
# nothing about the problem or the algebra: on the full page the model
# reads "y = 2x - 1, y = -x + 5" beside a sketch and reports two lines
# when one is drawn. Isolated and zoomed, it counts strokes.
VISUAL_WORK_VERIFY_SCHEMA: ToolSchema = {
    "name": "return_drawing_inventory",
    "description": "Report exactly what is drawn in this cropped image.",
    "input_schema": {
        "type": "object",
        "properties": {
            "has_drawing": {
                "type": "boolean",
                "description": "False if the crop shows no graph/diagram/sketch at all (only text, or blank).",
            },
            "elements": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "type": {
                            "type": "string",
                            "enum": ["line", "curve", "ray", "segment", "point",
                                     "shaded_region", "axis", "other"],
                            "description": "What kind of stroke or mark this is.",
                        },
                        "description": {
                            "type": "string",
                            "description": (
                                "What is visible: direction, roughly where it starts "
                                "and ends, whether it crosses an axis."
                            ),
                        },
                    },
                    "required": ["type", "description"],
                    "additionalProperties": False,
                },
                "description": (
                    "One entry per thing actually DRAWN in addition to any axes — each "
                    "stroke, mark, or shaded area. Trace strokes; never guess from "
                    "context. Observations ABOUT the drawing (where two lines cross, "
                    "what it looks like overall) are not elements — put them in notes."
                ),
            },
            "notes": {
                "type": "string",
                "description": (
                    "Observations about the drawing that are not themselves drawn "
                    "elements, e.g. where two lines intersect. Empty if none."
                ),
            },
            "labeled_points": {
                "type": "array",
                "items": {"type": "string"},
                "description": (
                    "Points ON the drawing that have a coordinate written right beside them, "
                    "e.g. \"(2, 3)\". Unlabeled dots do not count; numbers elsewhere on the page "
                    "do not count."
                ),
            },
            "unlabeled_dots": {
                "type": "integer",
                "description": "Dots or marks with no coordinate written beside them.",
            },
            "description": {"type": "string", "description": "One or two sentences of what is on the crop."},
        },
        "required": [
            "has_drawing", "elements", "notes", "labeled_points", "unlabeled_dots",
            "description",
        ],
        "additionalProperties": False,
    },
}

# ---------------------------------------------------------------------------
# AI Grading — per-problem grade output from the text-only grading call
# ---------------------------------------------------------------------------

AI_GRADING_SCHEMA: ToolSchema = {
    "name": "return_grades",
    "description": "Return the per-problem grades for the student's submission.",
    "input_schema": {
        "type": "object",
        "properties": {
            "grades": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "problem_position": {
                            "type": "integer",
                            "description": "1-based position matching the problem order.",
                        },
                        "student_answer": {
                            "type": ["string", "null"],
                            "description": (
                                "The student's final answer as you understood "
                                "it from the extraction. Wrap math in $...$ "
                                "for inline or $$...$$ for display so the "
                                "teacher sees rendered math, not raw LaTeX. "
                                "Set to null when the student left the problem "
                                "blank or the extraction couldn't recover an "
                                "answer — do NOT write placeholder prose like "
                                "\"No answer submitted\" or \"(blank)\". The "
                                "frontend renders an empty-state itself."
                            ),
                        },
                        "reasoning": {
                            "type": "string",
                            "description": (
                                "1-2 sentences, written BEFORE the grade: check the "
                                "student's work and say what decides it. Reference the "
                                "specific rubric criterion (by name) that drives the "
                                "decision. A finished verdict, not think-aloud. This "
                                "field is for the TEACHER — it drives the AI verdict card "
                                "on the review page."
                            ),
                        },
                        "score_status": {
                            "type": "string",
                            "enum": ["full", "partial", "zero"],
                            "description": "full = 100%, partial = 1-99%, zero = 0%.",
                        },
                        "percent": {
                            "type": "number",
                            "description": "0-100. Forced to 100 for full, 0 for zero. Teacher-meaningful for partial.",
                        },
                        "confidence": {
                            "type": "number",
                            "description": (
                                "Calibrated confidence in this grade, 0.0 to 1.0. "
                                "See the system prompt's calibration bands — be honest, "
                                "don't inflate. Below 0.4 means you're guessing and your "
                                "reasoning should say why."
                            ),
                        },
                        "student_feedback": {
                            "type": "string",
                            "description": (
                                "Short, second-person feedback the STUDENT will see "
                                "when the teacher publishes the grade. Distinct from "
                                "`reasoning`, which explains your call to the teacher. "
                                "1-2 sentences, constructive, no grading jargon. See "
                                "the system prompt for voice rules and examples."
                            ),
                        },
                        "deductions": {
                            "type": "array",
                            "description": (
                                "Itemized point-deduction ledger that RECONCILES to "
                                "`percent`: 100 minus the sum of every entry's "
                                "`points_off` must equal `percent`. For FULL credit "
                                "emit an empty list `[]` (nothing was taken off). For "
                                "PARTIAL, list one entry per distinct thing that lost "
                                "points so the entries sum to (100 - percent). For "
                                "ZERO, the entries sum to ~100 (a single 'no valid "
                                "work' / 'final answer wrong' item is fine). Each "
                                "entry cites the rubric criterion that drove it and, "
                                "where the deduction is about a specific written step, "
                                "the step it refers to."
                            ),
                            "items": {
                                "type": "object",
                                "properties": {
                                    "points_off": {
                                        "type": "integer",
                                        "description": (
                                            "Points removed for this issue, on the "
                                            "0-100 percent scale. Positive integer. "
                                            "All entries' points_off sum to "
                                            "(100 - percent)."
                                        ),
                                    },
                                    "reason": {
                                        "type": "string",
                                        "description": (
                                            "Concise, teacher-facing reason for this "
                                            "deduction, naming the rubric criterion "
                                            "(e.g. 'Arithmetic slip dividing 15/3 — "
                                            "Partial credit: small execution error'). "
                                            "One short phrase, not a paragraph."
                                        ),
                                    },
                                    "step_ref": {
                                        "type": ["integer", "null"],
                                        "description": (
                                            "The N of the \"Step N\" line in this "
                                            "problem's student work that this "
                                            "deduction is about (numbered from 1 "
                                            "within the problem), for the review UI "
                                            "to highlight that step. Null "
                                            "when the deduction isn't tied to one "
                                            "specific step (e.g. 'no work shown', "
                                            "'final answer wrong')."
                                        ),
                                    },
                                    "rule_id": {
                                        "type": ["string", "null"],
                                        "description": (
                                            "The bracketed id of the class rule "
                                            "this deduction applies, when it applies "
                                            "one. Null otherwise, and always null when "
                                            "the rubric lists no class rules."
                                        ),
                                    },
                                },
                                "required": ["points_off", "reason", "step_ref", "rule_id"],
                                "additionalProperties": False,
                            },
                        },
                    },
                    "required": [
                        "problem_position", "student_answer", "reasoning",
                        "score_status", "percent", "confidence", "student_feedback",
                        "deductions",
                    ],
                    "additionalProperties": False,
                },
                "description": "One grade entry per problem, in problem order.",
            },
        },
        "required": ["grades"],
        "additionalProperties": False,
    },
}

# Agent tool: submit the rubric for a single sampled problem. The
# agent calls this as it moves through problems in the conversation.
# Rejected by the server if zero student turns have been recorded
# yet (the agent must probe at least once before verdicting).
#
# The rubric has six dimensions; paraphrase_originality and
# causal_fluency are always required because the open walkthrough
# produces signal on both. transfer / prediction / authority_resistance
# are optional ("not_probed") because they depend on whether the agent
# chose to ask that kind of follow-up. self_correction is observed
# passively and may be "not_observed" when there wasn't enough turn
# volume to judge.
INTEGRITY_SUBMIT_VERDICT_SCHEMA: ToolSchema = {
    "name": "submit_problem_verdict",
    "description": (
        "Record the rubric for ONE sampled problem. Call this when "
        "you have enough signal to score at least paraphrase_originality "
        "and causal_fluency. You must have had at least one back-and-"
        "forth with the student first."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "problem_id": {
                "type": "string",
                "description": (
                    "UUID of the problem you're verdicting on (from the "
                    "problem list provided at the start)."
                ),
            },
            "rubric": {
                "type": "object",
                "description": (
                    "Six-dimension rubric. paraphrase_originality and "
                    "causal_fluency are required. Others can be "
                    "'not_probed' when you didn't ask that kind of "
                    "question, or 'not_observed' for self_correction when "
                    "you haven't seen enough to judge."
                ),
                "properties": {
                    "paraphrase_originality": {
                        "type": "string",
                        "enum": ["low", "mid", "high"],
                        "description": (
                            "How original vs textbook-verbatim their "
                            "phrasing was. low = generic definitions / "
                            "copy-paste feel. high = clearly their own words."
                        ),
                    },
                    "causal_fluency": {
                        "type": "string",
                        "enum": ["low", "mid", "high"],
                        "description": (
                            "How smoothly they explained WHY, not just "
                            "what. low = disconnected facts or 'just because'. "
                            "high = smooth causal chain linking steps."
                        ),
                    },
                    "transfer": {
                        "type": "string",
                        "enum": ["low", "mid", "high", "not_probed"],
                        "description": (
                            "If you asked a 'what if X were different?' "
                            "twist, how well they handled it."
                        ),
                    },
                    "prediction": {
                        "type": "string",
                        "enum": ["low", "mid", "high", "not_probed"],
                        "description": (
                            "If you asked them to predict the direction "
                            "of an answer before calculating, how well."
                        ),
                    },
                    "authority_resistance": {
                        "type": "string",
                        "enum": ["low", "mid", "high", "not_probed"],
                        "description": (
                            "If you floated a plausible-but-wrong premise, "
                            "did they push back? low = accepted it, "
                            "high = caught and corrected you."
                        ),
                    },
                    "self_correction": {
                        "type": "string",
                        "enum": ["low", "mid", "high", "not_observed"],
                        "description": (
                            "Did they catch their own errors mid-explanation? "
                            "Observed passively — you don't prompt for this."
                        ),
                    },
                },
                "required": ["paraphrase_originality", "causal_fluency"],
                "additionalProperties": False,
            },
            "reasoning": {
                "type": "string",
                "description": (
                    "One sentence, teacher-facing — what swung you to "
                    "these rubric scores."
                ),
            },
        },
        "required": ["problem_id", "rubric", "reasoning"],
        "additionalProperties": False,
    },
}

# Agent tool: generate a fresh isomorphic problem for the inline
# ambiguity disambiguator. Used when the student has correct work on
# paper but cannot articulate any of it AND behavioral signal is clean
# — could be ESL/anxious/bad-at-verbalizing rather than cheating. The
# agent presents the variant in-chat and asks for the APPROACH (not a
# full solution). Call sparingly — once per session max.
INTEGRITY_GENERATE_VARIANT_SCHEMA: ToolSchema = {
    "name": "generate_variant",
    "description": (
        "Generate a fresh isomorphic problem to disambiguate the "
        "'correct work on paper but cannot articulate it' case when "
        "behavioral signal is clean (not obviously cheating). The "
        "student may be ESL/anxious/bad-at-verbalizing rather than "
        "dishonest. Single use per session.\n\n"
        "Usage protocol:\n"
        "1. Call generate_variant(problem_id). The tool returns the "
        "variant text.\n"
        "2. Present the variant in-chat: \"Here's a similar problem: "
        "[variant]. How would you approach this one?\" Do NOT ask them "
        "to solve it fully.\n"
        "3. Score the response when calling finish_check via "
        "inline_variant_result:\n"
        "   - 'specific_approach': student referenced concrete structure "
        "(features, numbers, setup) of the variant — upgrade to pass.\n"
        "   - 'approach_after_followup': gave a generic answer, then a "
        "follow-up 'what's the first thing you'd write down?' got a "
        "reasonable first step — upgrade to pass.\n"
        "   - 'blank_or_wrong': still blank or wrong after the follow-up "
        "— confirm flag_for_review.\n\n"
        "Set inline_variant_result='not_applicable' on finish_check when "
        "you didn't use this tool."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "problem_id": {
                "type": "string",
                "description": (
                    "UUID of the original problem whose structure the "
                    "variant should mirror."
                ),
            },
        },
        "required": ["problem_id"],
        "additionalProperties": False,
    },
}

# Agent tool: finish the whole check. Call only after every sampled
# problem has a rubric. The server validates coverage and otherwise
# rejects the call.
# Per-reply engagement label for the integrity chat. Called alongside the
# agent's reply to every student message; the server stores it on that
# student turn and drives the "answer in your own words" nudge + the
# teacher's "didn't engage" note from it (api/core/integrity_pipeline.py).
INTEGRITY_ENGAGEMENT_VALUES = ("answering", "honest_confusion", "not_trying")
# The agent's read of the student's first reply to the understanding check,
# made in the same response as its hint — before any guided recovery can
# colour it. `missed` locks out `pass` (see _apply_finish_check).
INTEGRITY_CHECK_REPLY_VALUES = ("not_a_check_reply", "handled", "missed")
INTEGRITY_LABEL_REPLY_SCHEMA: ToolSchema = {
    "name": "label_student_reply",
    "description": (
        "Label the student's LATEST message. Call exactly once in every "
        "response that follows a student message, alongside your reply "
        "text. Never affects the verdict on its own."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "engagement": {
                "type": "string",
                "enum": list(INTEGRITY_ENGAGEMENT_VALUES),
                "description": (
                    "answering = any real attempt, even a wrong or partial "
                    "one or a guess. honest_confusion = a specific question "
                    "or a named confusion. not_trying = a bare 'idk' / 'I don't "
                    "know how to explain', filler, or evasion with no "
                    "attempt at all."
                ),
            },
            "wrapping_up": {
                "type": "boolean",
                "description": (
                    "true when this reply closes the conversation (a "
                    "goodbye, or you're about to submit the verdict). "
                    "false when you're asking or teaching and expect the "
                    "student to answer."
                ),
            },
            "understanding_check": {
                "type": "string",
                "enum": list(INTEGRITY_CHECK_REPLY_VALUES),
                "description": (
                    "Only for the student's FIRST reply to your "
                    "understanding-check probe: handled = they get your "
                    "twist right (direction and why) on their own — even "
                    "inside a broader answer that covers other cases too. "
                    "missed = wrong, stuck, or no answer to your twist. "
                    "Every other message is not_a_check_reply. Once you "
                    "guide them after a missed check, a pass is ruled out, "
                    "however well they do."
                ),
            },
        },
        "required": ["engagement", "wrapping_up", "understanding_check"],
    },
}

INTEGRITY_FINISH_CHECK_SCHEMA: ToolSchema = {
    "name": "finish_check",
    "description": (
        "Finish the integrity check. Emit exactly one of four "
        "dispositions based on rubrics + behavioral signals. Call only "
        "after every sampled problem has a submit_problem_verdict."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "disposition": {
                "type": "string",
                "enum": [
                    "pass",
                    "needs_practice",
                    "tutor_pivot",
                    "flag_for_review",
                ],
                "description": (
                    "pass = understood deeply (rubric strong, behavioral "
                    "clean). needs_practice = procedural only (can describe "
                    "steps but can't say why — did the work, thin theory). "
                    "tutor_pivot = student got the problem WRONG on paper "
                    "and is lost (learning, not cheating). flag_for_review = "
                    "correct work on paper but can't genuinely explain or "
                    "justify their own method under questioning — teacher "
                    "reviews."
                ),
            },
            "summary": {
                "type": "string",
                "description": (
                    "One sentence, teacher-facing, summarising the whole "
                    "check."
                ),
            },
            "headline": {
                "type": "string",
                "maxLength": 80,
                "description": (
                    "4-8 word verdict title — the at-a-glance label the "
                    "teacher sees on the submission card. Match the style "
                    "of the canonical examples in the system prompt's "
                    "finish_check section. Use the canonical phrasing when "
                    "it accurately describes this chat; adapt only when it "
                    "doesn't fit. Don't claim a skill, arc, or behavior "
                    "that didn't appear in this chat."
                ),
            },
            "inline_variant_result": {
                "type": "string",
                "enum": [
                    "specific_approach",
                    "approach_after_followup",
                    "blank_or_wrong",
                    "not_applicable",
                ],
                "description": (
                    "If you used generate_variant to disambiguate, report "
                    "the outcome. specific_approach = student referenced "
                    "concrete structure in their approach (upgrade to pass). "
                    "approach_after_followup = needed a 'first step?' "
                    "follow-up but then gave a reasonable answer (upgrade "
                    "to pass). blank_or_wrong = couldn't articulate an "
                    "approach even after follow-up (confirms flag). "
                    "not_applicable = you didn't use the variant."
                ),
            },
        },
        "required": [
            "disposition", "summary", "headline", "inline_variant_result",
        ],
        "additionalProperties": False,
    },
}


INTEGRITY_ANSWER_EQUIVALENCE_SCHEMA: ToolSchema = {
    "name": "return_answer_equivalence",
    "description": (
        "Decide, per problem, whether the student's final answer is "
        "mathematically equivalent to the answer key. Used by the "
        "integrity checker before the chat starts to pick which problem "
        "to probe — see api.core.integrity_pipeline.check_answer_correctness."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "results": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "problem_position": {
                            "type": "integer",
                            "description": (
                                "1-based homework position, matching the "
                                "problem list in the user message."
                            ),
                        },
                        "equivalent": {
                            "type": "boolean",
                            "description": (
                                "True iff the student's answer is "
                                "mathematically equivalent to the answer "
                                "key. Equivalent forms (1/2 == 0.5 == "
                                "\\frac{1}{2}, x=5 == 5, matrices written "
                                "with or without a leading variable label) "
                                "are equivalent. Different numeric values "
                                "or different mathematical objects are not."
                            ),
                        },
                    },
                    "required": ["problem_position", "equivalent"],
                    "additionalProperties": False,
                },
                "description": (
                    "One entry per problem in the user message, in any order."
                ),
            },
        },
        "required": ["results"],
        "additionalProperties": False,
    },
}


# Silent per-wrong-problem misconception diagnosis. Runs after
# check_answer_correctness identifies the wrong problems; one call per
# wrong problem (excluding the chat-probed one). Output is teacher-
# facing only — never surfaced to the student.
INTEGRITY_DIAGNOSE_WRONG_SCHEMA: ToolSchema = {
    "name": "return_misconception_diagnosis",
    "description": (
        "Hypothesize the student's likely misunderstanding from their "
        "written work on a single problem they got wrong. Used by the "
        "integrity checker's silent per-problem diagnosis pass — see "
        "api.core.integrity_ai.diagnose_wrong_problem."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "note": {
                "type": "string",
                "maxLength": 400,
                "description": (
                    "2-3 sentence teacher-facing hypothesis of what the "
                    "student likely misunderstood. Be concrete — name "
                    "the specific rule, sign, or step. Frame as "
                    "\"appears to...\" or \"looks like the student...\"; "
                    "never use \"wrong\" or \"incorrect\" or accuse."
                ),
            },
            "kind": {
                "type": "string",
                "enum": ["procedural_slip", "conceptual_gap"],
                "description": (
                    "procedural_slip = concept understood, execution "
                    "slipped (arithmetic error, sign flip, dropped term). "
                    "conceptual_gap = the student misunderstands the "
                    "underlying rule or method, not just the execution."
                ),
            },
        },
        "required": ["note", "kind"],
        "additionalProperties": False,
    },
}


# One question in, one boolean out: does it ask the student to draw? Used
# for question text that no generation call wrote (a teacher's edit, an
# accepted Workshop rewrite). Generation and worksheet upload get the same
# field from GENERATE_QUESTIONS_SCHEMA; regeneration from REGENERATE_QA_SCHEMA.
REQUIRES_DRAWING_SCHEMA: ToolSchema = {
    "name": "return_requires_drawing",
    "description": "Say whether the question asks the student to produce a drawing.",
    "input_schema": {
        "type": "object",
        "properties": {
            "requires_drawing": {
                "type": "boolean",
                "description": (
                    "True if the question asks the STUDENT to produce a drawing: a "
                    "graph, plot, sketch, number line, diagram, data display, or "
                    "construction. False for a printed figure the student only reads, "
                    "a multiple-choice 'which graph', a negated or optional drawing, "
                    "or 'draw' meaning something else (draw a card)."
                ),
            },
        },
        "required": ["requires_drawing"],
        "additionalProperties": False,
    },
}


# What a correct graph for one question must visibly show, written once
# per question from its answer key. Each item is judged later against a
# crop of the student's drawing, so it has to be something a picture can
# settle on its own.
GRAPH_CHECKLIST_SCHEMA: ToolSchema = {
    "name": "return_graph_checklist",
    "description": "List what a correct drawing for this question must visibly show.",
    "input_schema": {
        "type": "object",
        "properties": {
            "asks_for_drawing": {
                "type": "boolean",
                "description": (
                    "False when the question doesn't ask the student to draw anything "
                    "(a calculation, or only reading a printed figure); then list no items."
                ),
            },
            "items": {
                "type": "array",
                "maxItems": MAX_CHECKLIST_ITEMS,
                "items": {
                    "type": "object",
                    "properties": {
                        "text": {
                            "type": "string",
                            "description": (
                                "One feature, stated so someone looking only at the "
                                "drawing can say yes or no: what is drawn and where, "
                                "with the exact values from the answer key (e.g. "
                                "\"Vertical asymptote drawn at x = 2\"). Never "
                                "\"correct\" or \"accurate\" without saying what."
                            ),
                        },
                        "points": {
                            "type": "integer",
                            "minimum": 1,
                            "description": "Points this feature is worth.",
                        },
                        "rule_id": {
                            "type": ["string", "null"],
                            "description": (
                                "The bracketed id of the class rule this item is, "
                                "when it is exactly that rule; null otherwise."
                            ),
                        },
                    },
                    "required": ["text", "points", "rule_id"],
                    "additionalProperties": False,
                },
            },
        },
        "required": ["asks_for_drawing", "items"],
        "additionalProperties": False,
    },
}

# One look at one student's drawing against that checklist. The model sees
# the crop and the item text only: never the question, the answer key or
# the student's written work, which is what primed the full-page reader to
# describe the graph the student meant rather than the one on the page.
DRAWING_CHECK_SCHEMA: ToolSchema = {
    "name": "return_drawing_check",
    "description": "Say, item by item, whether this drawing shows each feature.",
    "input_schema": {
        "type": "object",
        "properties": {
            "in_view": {
                "type": "string",
                "enum": ["whole", "cut_off", "not_found"],
                "description": (
                    "whole: the entire drawing is in the image. cut_off: part of it "
                    "runs past an edge. not_found: no graph or drawing for this "
                    "problem is in the image."
                ),
            },
            "items": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "n": {"type": "integer", "description": "The item's number, as given."},
                        "verdict": {
                            "type": "string",
                            "enum": ["yes", "no", "unclear"],
                            "description": (
                                "yes: clearly drawn as described. no: visibly missing, "
                                "or drawn differently. unclear: this image can't settle it."
                            ),
                        },
                        "seen": {
                            "type": "string",
                            "description": (
                                "One short sentence on what is actually drawn for this "
                                "item, e.g. \"Dashed vertical line at x = 3, unlabeled.\""
                            ),
                        },
                    },
                    "required": ["n", "verdict", "seen"],
                    "additionalProperties": False,
                },
            },
        },
        "required": ["in_view", "items"],
        "additionalProperties": False,
    },
}


# The same schemas with construction figures (see _CONSTRUCTION_FIGURE_SCHEMA).
# Learn-mode decomposition keeps the shape forms for now.
GENERATE_QUESTIONS_CONSTRUCTION_SCHEMA: ToolSchema = _with_construction_figures(GENERATE_QUESTIONS_SCHEMA)
BANK_CHAT_REPLY_CONSTRUCTION_SCHEMA: ToolSchema = _with_construction_figures(BANK_CHAT_REPLY_SCHEMA)
REGENERATE_QA_CONSTRUCTION_SCHEMA: ToolSchema = _with_construction_figures(REGENERATE_QA_SCHEMA)


def _with_fact_cards(props: dict[str, Any], text_field: str) -> None:
    """A problem the AI writes with a figure carries its fact card
    (api/core/geometry/fact_card.py): code writes the problem's text from
    the card and checks the figure against it. The chat schema doesn't take
    one yet (its recorded teacher-problem eval would no longer replay)."""
    from api.core.geometry.fact_card import CARD_SCHEMA, CONTEXT_FIELD, HINT_FIELD

    props["figure_facts"] = CARD_SCHEMA
    props["context"] = CONTEXT_FIELD
    props["hint"] = HINT_FIELD
    props[text_field] = {
        **props[text_field],
        "description": (
            props[text_field]["description"] + " For a problem with figure_facts, leave this empty: code "
            "writes the problem's text from the card."
        ),
    }


_with_fact_cards(
    GENERATE_QUESTIONS_CONSTRUCTION_SCHEMA["input_schema"]["properties"]["questions"]["items"]["properties"], "text",
)
_with_fact_cards(REGENERATE_QA_CONSTRUCTION_SCHEMA["input_schema"]["properties"], "question")
# A generated problem's solution: step figures in the construction form when
# the problem has a checked construction figure to build on, else none.
DECOMPOSITION_CONSTRUCTION_SCHEMA: ToolSchema = _with_construction_figures(DECOMPOSITION_SCHEMA)
DECOMPOSITION_NO_FIGURES_SCHEMA: ToolSchema = copy.deepcopy(DECOMPOSITION_SCHEMA)
del DECOMPOSITION_NO_FIGURES_SCHEMA["input_schema"]["properties"]["steps"]["items"]["properties"]["figure_spec"]
BANK_CHAT_REPLY_CONSTRUCTION_SCHEMA["input_schema"]["properties"]["reply"]["description"] = (
    "Conversational response to the teacher. Keep it short (1-3 sentences). "
    "Don't describe a figure here: code writes the sentence about the figure "
    "from what it actually drew."
)

# The one retry after the checker rejects a construction figure.
FIGURE_REDRAW_SCHEMA: ToolSchema = {
    "name": "return_figure",
    "description": "Return the corrected figure.",
    "input_schema": {
        "type": "object",
        "properties": {"figure_spec": _CONSTRUCTION_FIGURE_SCHEMA},
        "required": ["figure_spec"],
    },
}


# The note a student reads under a graph problem, written after both its
# parts are graded (`graph_feedback`).
GRAPH_FEEDBACK_SCHEMA: ToolSchema = {
    "name": "return_student_note",
    "description": "The short note the student reads under this problem.",
    "input_schema": {
        "type": "object",
        "properties": {
            "feedback": {
                "type": "string",
                "description": "1 to 3 sentences to the student, agreeing with the score.",
            },
        },
        "required": ["feedback"],
    },
}


# One question in, its method tags out. Used for question text that no
# generation call wrote (a teacher's edit, an accepted Workshop rewrite).
METHOD_REQUIREMENTS_SCHEMA: ToolSchema = {
    "name": "return_method_requirements",
    "description": "List how the question restricts the way it must be answered.",
    "input_schema": {
        "type": "object",
        "properties": {"tags": _METHOD_REQUIREMENTS_PROPERTY},
        "required": ["tags"],
        "additionalProperties": False,
    },
}

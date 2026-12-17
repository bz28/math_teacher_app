"""Probes — one module per AI feature under test.

PROBES is the registry the CLI uses to build a probe by name and to map a
changeset to the probe(s) that should run (`for-diff`).
"""

from collections.abc import Callable

from tests.harness.probe import Probe
from tests.harness.probes.construction_figures import ConstructionFiguresProbe
from tests.harness.probes.drawing_eval import DrawingEvalProbe
from tests.harness.probes.drawing_flag import DrawingFlagProbe
from tests.harness.probes.extraction_fidelity import ExtractionFidelityProbe
from tests.harness.probes.generation import GenerationProbe
from tests.harness.probes.geometry import GeometryProbe
from tests.harness.probes.grading import GradingProbe
from tests.harness.probes.graph_check import GraphCheckProbe
from tests.harness.probes.integrity import IntegrityProbe
from tests.harness.probes.latex import LatexProbe
from tests.harness.probes.method_tags import MethodTagsProbe

PROBES: dict[str, Callable[[int], Probe]] = {
    "geometry": lambda count: GeometryProbe(count=count),
    # Curated probe: the per-topic count is a fixed property of the suite, not
    # the CLI --count, so a default `--probe generation` run is predictable.
    "generation": lambda count: GenerationProbe(),
    # LaTeX-integrity guard — real generation over LaTeX-heavy topics, fails on
    # the control-char corruption signature.
    "latex": lambda count: LatexProbe(count=count),
    # Grading-quality golden set: a fixed 12-case labeled suite, so (like
    # generation) the per-case count is a property of the suite, not --count.
    "grading": lambda count: GradingProbe(),
    # Integrity-judgment golden set: a fixed 14-case labeled suite driving the
    # real conversational agent. Like grading, the suite size is a property of
    # the corpus, not --count. $0 replay gates the scaffolding; --mode record
    # re-records for a judgment sweep.
    "integrity": lambda count: IntegrityProbe(),
    # Extraction fidelity: synthetic pages with known ground truth, drawn small
    # and soft so the reader is under pressure to guess. The suite size is a
    # property of the corpus, not --count.
    "extraction-fidelity": lambda count: ExtractionFidelityProbe(),
    # Drawings: first read vs the zoomed second look on pages with known
    # drawings, plus a grading ablation. Replays from its own committed
    # cassette dir (_cassettes/drawing_eval/).
    "drawing-eval": lambda count: DrawingEvalProbe(),
    # The requires-drawing classification call vs the regex vs the labels.
    "drawing-flag": lambda count: DrawingFlagProbe(),
    # The method-tags classification call vs the keyword net vs the labels.
    # Its cassette is hand-written until a paid record (see the module).
    "method-tags": lambda count: MethodTagsProbe(),
    # Graph checklist check: synthetic graphs with known features judged
    # against a fixed checklist; guards "never yes for what isn't drawn".
    # Replays from _cassettes/graph_check/.
    "graph-check": lambda count: GraphCheckProbe(),
    # Geometry construction figures drawn on a teacher's request in the
    # workshop chat: checker + one retry + the code-written reply, on real
    # prod problems. Replays from _cassettes/construction_figures/.
    "construction-figures": lambda count: ConstructionFiguresProbe(),
}

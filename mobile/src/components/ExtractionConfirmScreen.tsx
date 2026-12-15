import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ActivityIndicator,
  Image,
  KeyboardAvoidingView,
  Platform,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";
import { Ionicons } from "@expo/vector-icons";
import * as Haptics from "expo-haptics";
import { AnimatedPressable } from "./AnimatedPressable";
import { Button } from "./Button";
import { Eyebrow } from "./Eyebrow";
import { ImageZoomModal } from "./ImageZoomModal";
import { MathText } from "./MathText";
import {
  confirmExtraction,
  FLAG_NOTE_MAX,
  flagExtraction,
  getSubmission,
  type SubmissionFile,
  type SubmissionState,
} from "../services/api";
import { confidenceBand, groupExtraction } from "../utils/extraction";
import { answerPreview, FLAG_NOTE_STARTERS, flagNoteReady, withStarter } from "../utils/extractionFlag";
import { useColors, spacing, typography, radii, type ColorPalette } from "../theme";

const POLL_MS = 2500;
// Give up on the "Reading your work…" wait after this long and offer a retry
// instead of spinning forever on a stalled extraction. Mirrors the integrity
// chat's PREPARE_TIMEOUT_MS / web's pending-view timeout.
const EXTRACTION_TIMEOUT_MS = 90_000;

interface Props {
  assignmentId: string;
  onDone: () => void;
  /** After confirming when integrity is enabled, open the explain-your-work chat. */
  onIntegrityCheck: (submissionId: string) => void;
  /** The student flagged the reading and may retake their photos (the
   *  server's `can_retake`): open the upload screen in retake mode. */
  onRetake?: () => void;
}

/**
 * Post-submit step. Polls the submission until the OCR extraction is ready,
 * then asks the student to confirm what the reader pulled from their work
 * (so grading/integrity can run on accurate text) or flag it as wrong (which
 * routes the submission to manual teacher grading). If the assignment has
 * neither integrity nor AI grading, there's nothing to confirm — we just
 * acknowledge the submission.
 */
export function ExtractionConfirmScreen({ assignmentId, onDone, onIntegrityCheck, onRetake }: Props) {
  const colors = useColors();
  const styles = useMemo(() => makeStyles(colors), [colors]);
  const [state, setState] = useState<SubmissionState | null>(null);
  const [error, setError] = useState(false);
  const [acting, setActing] = useState(false);
  // Sparse OCR corrections, keyed "{position}:{step_num}" / "{position}:final".
  // Only touched fields land here; sent to confirm-extraction.
  const [edits, setEdits] = useState<Record<string, string>>({});
  const [zoomFile, setZoomFile] = useState<SubmissionFile | null>(null);
  // "Something looks wrong" first asks which problem looks wrong: picking
  // one scrolls to it in fix mode (fields highlighted + a hint naming it,
  // then the usual confirm). "The whole reading is wrong" → a required
  // note, then the flag, with any edits kept for the teacher. Mirrors web
  // (submission-extraction-confirm-view.tsx).
  const [flagStep, setFlagStep] = useState<"which" | "note" | null>(null);
  const [fixMode, setFixMode] = useState(false);
  const [fixTarget, setFixTarget] = useState<number | null>(null);
  // Where each problem card sits in the scroll, so a picked problem can be
  // scrolled to.
  const problemY = useRef<Record<number, number>>({});
  const [note, setNote] = useState("");
  const [flagError, setFlagError] = useState<string | null>(null);
  const scrollRef = useRef<ScrollView>(null);
  // Elapsed sense + give-up fallback for the "Reading your work…" wait.
  const [prepElapsedMs, setPrepElapsedMs] = useState(0);
  const [prepTimedOut, setPrepTimedOut] = useState(false);
  const [pollNonce, setPollNonce] = useState(0);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const needsExtraction = (s: SubmissionState) => s.integrity_check_enabled || s.ai_grading_enabled;
  const settled = (s: SubmissionState) =>
    !needsExtraction(s) ||
    s.extraction != null ||
    s.extraction_confirmed_at != null ||
    s.extraction_flagged_at != null;

  useEffect(() => {
    let active = true;
    const startedAt = Date.now();
    setPrepTimedOut(false);
    setPrepElapsedMs(0);
    const tick = async () => {
      const stalled = Date.now() - startedAt >= EXTRACTION_TIMEOUT_MS;
      try {
        const s = await getSubmission(assignmentId);
        if (!active) return;
        setState(s);
        setError(false);
        if (!settled(s)) {
          // Stalled extraction: stop the spinner and offer a retry instead
          // of polling forever.
          if (stalled) {
            setPrepTimedOut(true);
            return;
          }
          setPrepElapsedMs(Date.now() - startedAt);
          timer.current = setTimeout(tick, POLL_MS);
        }
      } catch {
        if (!active) return;
        setError(true);
        // Transient blip — keep polling so the screen recovers on its own
        // rather than stalling on the spinner until the user re-enters.
        if (stalled) {
          setPrepTimedOut(true);
          return;
        }
        setPrepElapsedMs(Date.now() - startedAt);
        timer.current = setTimeout(tick, POLL_MS);
      }
    };
    tick();
    return () => {
      active = false;
      if (timer.current) clearTimeout(timer.current);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [assignmentId, pollNonce]);

  const doConfirm = useCallback(async () => {
    if (!state || acting) return;
    setActing(true);
    try {
      await confirmExtraction(state.submission_id, edits);
      Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success);
      // Confirming kicks off grading + (if enabled) the integrity check.
      if (state.integrity_check_enabled) onIntegrityCheck(state.submission_id);
      else onDone();
    } catch {
      setActing(false);
      Haptics.notificationAsync(Haptics.NotificationFeedbackType.Error);
      // If the reading moved on (flagged elsewhere, or the teacher had the
      // AI grade it, which closes it), re-read it so the screen settles on
      // the right state instead of a Confirm that keeps failing.
      getSubmission(assignmentId).then(setState).catch(() => {});
    }
  }, [state, acting, edits, onDone, onIntegrityCheck, assignmentId]);

  const doFlag = useCallback(async () => {
    if (!state || acting || !flagNoteReady(note)) return;
    setActing(true);
    setFlagError(null);
    try {
      await flagExtraction(state.submission_id, { note, edits });
      Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success);
      onDone();
    } catch (e) {
      setActing(false);
      Haptics.notificationAsync(Haptics.NotificationFeedbackType.Error);
      // The server's own detail when it sent one (e.g. "already confirmed");
      // a plain retry line for network / 5xx failures.
      const msg = e instanceof Error ? e.message : "";
      setFlagError(
        msg && !msg.startsWith("Request failed") ? msg : "Couldn't send it to your teacher. Try again.",
      );
      // If the submission moved on (confirmed or flagged elsewhere), re-read
      // it so the screen settles on the right state instead of looping.
      getSubmission(assignmentId).then(setState).catch(() => {});
    }
  }, [state, acting, note, edits, onDone, assignmentId]);

  const startFixing = useCallback((position: number) => {
    setFlagStep(null);
    setFixMode(true);
    setFixTarget(position);
    Haptics.selectionAsync();
    scrollRef.current?.scrollTo({ y: Math.max(0, (problemY.current[position] ?? 0) - spacing.md), animated: true });
  }, []);

  // Record a line's text, dropping it when it's back to what was read —
  // touching a field isn't a correction (matches web's commit()).
  const setLine = useCallback((key: string, text: string, original: string) => {
    setEdits((e) => {
      const next = { ...e };
      if (text.trim() === original.trim()) delete next[key];
      else next[key] = text;
      return next;
    });
  }, []);

  // ── States ────────────────────────────────────────────
  if (error && !state) {
    return (
      <Centered styles={styles} colors={colors}>
        <Ionicons name="cloud-offline-outline" size={40} color={colors.textMuted} />
        <Text style={styles.bodyText}>Couldn't load your submission</Text>
        <Button label="Done" variant="secondary" onPress={onDone} />
      </Centered>
    );
  }

  if (!state) {
    return (
      <Centered styles={styles} colors={colors}>
        <ActivityIndicator size="large" color={colors.primary} />
        <Text style={styles.bodyText}>Loading…</Text>
      </Centered>
    );
  }

  // Already resolved, or nothing to confirm → acknowledge.
  // `reading_closed`: the teacher had the AI grade it before a confirm.
  if (
    !needsExtraction(state) ||
    state.extraction_confirmed_at ||
    state.extraction_flagged_at ||
    state.reading_closed
  ) {
    return (
      <Centered styles={styles} colors={colors}>
        <Ionicons name="checkmark-circle" size={48} color={colors.success} />
        <Text style={styles.doneTitle}>Submitted!</Text>
        <Text style={styles.bodyText}>
          {state.extraction_flagged_at
            ? "Your teacher will grade this by hand."
            : state.reading_closed && !state.extraction_confirmed_at
              ? "Your teacher has already graded this work, so the reading can't be changed now. Talk to your teacher if something looks wrong."
              : "You're all set — check back for your grade."}
        </Text>
        <Button label="Done" onPress={onDone} />
        {state.extraction_flagged_at && state.can_retake && onRetake ? (
          <View style={styles.retakeOffer}>
            <Text style={styles.retakeTitle}>Were your photos the problem?</Text>
            <Text style={styles.bodyText}>
              If a page was sideways, blurry or missing, take new photos and we'll read them again.
              Your teacher still sees your first ones.
            </Text>
            <Button label="Retake photos" variant="secondary" onPress={onRetake} />
          </View>
        ) : null}
      </Centered>
    );
  }

  // Extraction stalled past the timeout — stop spinning, offer a retry so the
  // student isn't stranded on an endless spinner. Work keeps processing
  // server-side, so a retry usually just picks up the finished result.
  if (state.extraction == null && prepTimedOut) {
    return (
      <Centered styles={styles} colors={colors}>
        <Ionicons name="time-outline" size={40} color={colors.textMuted} />
        <Text style={styles.doneTitle}>This is taking longer than usual</Text>
        <Text style={styles.bodyText}>
          Your work is saved. You can try again now or come back in a bit.
        </Text>
        <Button label="Try again" onPress={() => setPollNonce((n) => n + 1)} />
        <Button label="I'll check back later" variant="ghost" onPress={onDone} />
      </Centered>
    );
  }

  // Extraction still running. Offer an exit — it keeps processing server-side,
  // so the student isn't trapped if it's slow; they can confirm later.
  if (state.extraction == null) {
    const seconds = Math.floor(prepElapsedMs / 1000);
    return (
      <Centered styles={styles} colors={colors}>
        <ActivityIndicator size="large" color={colors.primary} />
        <Text style={styles.doneTitle}>Reading your work…</Text>
        <Text style={styles.bodyText}>
          This usually takes about 20 seconds.
          {seconds >= 10 ? ` (${seconds}s)` : ""}
        </Text>
        <Button label="I'll check back later" variant="ghost" onPress={onDone} />
      </Centered>
    );
  }

  // Extraction ready → confirm or flag.
  const band = confidenceBand(state.extraction.confidence);
  const groups = groupExtraction(state.extraction);
  const sourceFiles = state.files ?? [];
  // Only positioned groups render editable fields; with none, "Just a few
  // lines" would lead nowhere, so the step opens straight on the note.
  // Same test the tiles use, so the "which problem" step never opens empty.
  const canFixLines = groups.some(
    (g) => g.position != null && (g.steps.length > 0 || answerPreview(g.finalAnswer) != null),
  );
  const editCount = Object.keys(edits).length;
  const fieldStyle = [styles.editField, fixMode && styles.editFieldFix];
  return (
    <SafeAreaView style={styles.container}>
      <KeyboardAvoidingView
        style={styles.flex}
        behavior={Platform.OS === "ios" ? "padding" : undefined}
      >
      <ScrollView
        ref={scrollRef}
        contentContainerStyle={styles.scrollContent}
        showsVerticalScrollIndicator={false}
        keyboardShouldPersistTaps="handled"
      >
        <Eyebrow style={styles.eyebrow}>Check your work</Eyebrow>
        <Text style={styles.title}>Did we read this right?</Text>
        <Text style={styles.subtitle}>
          Here's what we pulled from your photos. Fix anything we misread, then confirm so we grade it accurately.
        </Text>

        {fixMode && (
          <View style={styles.fixHint} accessibilityRole="text" accessibilityLiveRegion="polite">
            <Ionicons name="pencil" size={16} color={colors.primary} />
            <Text style={styles.fixHintText}>
              {fixTarget != null
                ? `Fix the line on Problem ${fixTarget} that's wrong, then confirm.`
                : "Tap a line to fix it, then confirm."}
            </Text>
          </View>
        )}

        {sourceFiles.length > 0 && (
          <View style={styles.sourceBlock}>
            <Text style={styles.sourceLabel}>Your work · tap to enlarge</Text>
            <ScrollView
              horizontal
              showsHorizontalScrollIndicator={false}
              contentContainerStyle={styles.sourceRow}
              keyboardShouldPersistTaps="handled"
            >
              {sourceFiles.map((f, i) => {
                const isPdf = f.media_type === "application/pdf";
                return (
                  <AnimatedPressable
                    key={i}
                    style={styles.sourceThumbWrap}
                    onPress={() => setZoomFile(f)}
                    accessibilityLabel={`View page ${i + 1}`}
                  >
                    {isPdf ? (
                      <View style={[styles.sourceThumb, styles.sourcePdf]}>
                        <Ionicons name="document-text-outline" size={24} color={colors.textSecondary} />
                        <Text style={styles.sourcePdfText}>PDF</Text>
                      </View>
                    ) : (
                      <Image
                        source={{ uri: f.url }}
                        style={styles.sourceThumb}
                      />
                    )}
                  </AnimatedPressable>
                );
              })}
            </ScrollView>
          </View>
        )}

        {band !== "high" && (
          <View style={styles.confidenceBadge}>
            <Ionicons name="alert-circle-outline" size={14} color={colors.warningDark} />
            <Text style={styles.confidenceText}>
              {band === "low" ? "Some parts were hard to read" : "Double-check the parts below"}
            </Text>
          </View>
        )}

        {groups.length === 0 ? (
          <View style={styles.problem}>
            <Text style={styles.emptyStep}>We couldn't read any work from your photos.</Text>
          </View>
        ) : (
          groups.map((g) => {
            // The backend keys edits by problem_position, so only positioned
            // groups are editable; unattributed "Other work" stays read-only.
            const editable = g.position != null;
            const finalOriginal = g.finalAnswer
              ? g.finalAnswer.answer_plain || g.finalAnswer.answer_latex
              : "";
            return (
              <View
                key={g.position ?? "other"}
                style={[styles.problem, fixMode && g.position != null && g.position === fixTarget && styles.problemTarget]}
                onLayout={(e) => {
                  if (g.position != null) problemY.current[g.position] = e.nativeEvent.layout.y;
                }}
              >
                <Text style={styles.problemNum}>
                  {g.position == null ? "Other work" : `Problem ${g.position}`}
                </Text>
                {g.steps.map((s, i) => {
                  const original = s.plain_english || s.latex;
                  if (!editable) {
                    return (
                      <MathText
                        key={`${s.step_num}-${i}`}
                        text={original}
                        style={{ ...typography.body, fontSize: 14, color: colors.text }}
                      />
                    );
                  }
                  const key = `${g.position}:${s.step_num}`;
                  return (
                    <TextInput
                      key={`${s.step_num}-${i}`}
                      style={fieldStyle}
                      value={edits[key] ?? original}
                      onChangeText={(t) => setLine(key, t, original)}
                      multiline
                      placeholder="(blank to remove this line)"
                      placeholderTextColor={colors.textMuted}
                    />
                  );
                })}
                {g.finalAnswer && editable ? (
                  <View style={styles.answerRow}>
                    <Text style={styles.answerLabel}>Answer</Text>
                    <TextInput
                      style={[...fieldStyle, styles.answerField]}
                      value={edits[`${g.position}:final`] ?? finalOriginal}
                      onChangeText={(t) => setLine(`${g.position}:final`, t, finalOriginal)}
                      placeholder="(blank to remove)"
                      placeholderTextColor={colors.textMuted}
                    />
                  </View>
                ) : g.finalAnswer && (g.finalAnswer.answer_plain || g.finalAnswer.answer_latex) ? (
                  <Text style={styles.answer}>
                    Answer: {g.finalAnswer.answer_plain || g.finalAnswer.answer_latex}
                  </Text>
                ) : null}
              </View>
            );
          })
        )}

        {/* What confirming leads to, read the moment before the choice.
            Students drop off here in prod, so the reason to keep going
            lives on this screen too — not only inside the chat. */}
        {state.integrity_check_enabled && (
          <View style={styles.nextCard}>
            <Text style={styles.nextTitle}>Next: a quick chat about your work</Text>
            <Text style={styles.nextBody}>
              Your teacher reads it alongside your work — it's the best way to show them what you
              understand. Answer in your own words; nothing to look up.
            </Text>
          </View>
        )}

        {flagStep === "which" ? (
          <View style={styles.stepCard}>
            <Text style={styles.stepTitle}>Which problem looks wrong?</Text>
            <Text style={styles.stepBody}>
              Tap it and fix the line yourself. Under each number is the answer we read.
            </Text>
            {/* One decision: which problem. Fixing it is the steered path, so
                the tiles are the step; the whole-reading flag stays a real,
                always-visible button below — just quieter. */}
            <View style={styles.tiles}>
              {groups.map((g) => {
                if (g.position == null) return null;
                const answer = answerPreview(g.finalAnswer);
                if (g.steps.length === 0 && answer == null) return null;
                const position = g.position;
                return (
                  <AnimatedPressable
                    key={position}
                    style={styles.tile}
                    onPress={() => startFixing(position)}
                    accessibilityRole="button"
                    accessibilityLabel={
                      answer ? `Problem ${position}, we read ${answer}. Fix it.` : `Problem ${position}. Fix it.`
                    }
                  >
                    <Text style={styles.tileNum}>{position}</Text>
                    <Text style={[styles.tileAnswer, !answer && styles.tileNoAnswer]} numberOfLines={1}>
                      {answer ?? "no answer"}
                    </Text>
                  </AnimatedPressable>
                );
              })}
            </View>
            <AnimatedPressable
              style={styles.textAction}
              onPress={() => setFlagStep("note")}
              accessibilityRole="button"
              accessibilityLabel="The whole reading is wrong"
            >
              <Text style={styles.secondaryActionLink}>The whole reading is wrong</Text>
            </AnimatedPressable>
            <AnimatedPressable
              style={styles.textAction}
              onPress={() => setFlagStep(null)}
              accessibilityRole="button"
              accessibilityLabel="Never mind"
            >
              <Text style={styles.dismissText}>Never mind</Text>
            </AnimatedPressable>
          </View>
        ) : flagStep === "note" ? (
          <View style={styles.stepCard}>
            <Text style={styles.stepTitle}>What's wrong with the reading?</Text>
            <Text style={styles.stepBody}>
              Your teacher will grade this homework from your photos instead, so tell them where to look.
            </Text>
            <View style={styles.chips}>
              {FLAG_NOTE_STARTERS.map((starter) => (
                <AnimatedPressable
                  key={starter}
                  style={styles.chip}
                  onPress={() => setNote((n) => withStarter(n, starter))}
                  accessibilityRole="button"
                  accessibilityLabel={starter}
                >
                  <Text style={styles.chipText}>{starter}</Text>
                </AnimatedPressable>
              ))}
            </View>
            <TextInput
              style={[styles.editField, styles.noteField]}
              value={note}
              onChangeText={setNote}
              maxLength={FLAG_NOTE_MAX}
              multiline
              placeholder="Or say it in your own words, like: it read my 7s as 1s"
              placeholderTextColor={colors.textMuted}
              accessibilityLabel="What's wrong with the reading?"
              // The card sits at the bottom of the scroll; once the keyboard
              // is up (KeyboardAvoidingView shrinks the view), bring it back
              // into sight so the student can see what they type.
              onFocus={() => setTimeout(() => scrollRef.current?.scrollToEnd({ animated: true }), 250)}
            />
            <Text style={styles.noteMeta}>
              {editCount > 0
                ? `The ${editCount === 1 ? "line" : `${editCount} lines`} you fixed will go too.`
                : "Your teacher sees this with your photos."}
            </Text>
            {flagError && <Text style={styles.flagError}>{flagError}</Text>}
            <Button label="Send to my teacher" onPress={doFlag} loading={acting} disabled={!flagNoteReady(note)} />
            <Button
              label="Back"
              variant="ghost"
              onPress={() => setFlagStep(canFixLines ? "which" : null)}
              disabled={acting}
            />
          </View>
        ) : (
          <>
            <View style={styles.actions}>
              <Button label="Looks right" onPress={doConfirm} loading={acting} />
              <Button
                label="Something looks wrong"
                variant="secondary"
                onPress={() => setFlagStep(canFixLines ? "which" : "note")}
                disabled={acting}
              />
            </View>
            {canFixLines && (
              <Text style={styles.flagHint}>
                A line misread? Tap it and fix it yourself.
              </Text>
            )}
          </>
        )}
      </ScrollView>
      </KeyboardAvoidingView>
      <ImageZoomModal file={zoomFile} onClose={() => setZoomFile(null)} />
    </SafeAreaView>
  );
}

function Centered({
  children,
  styles,
  colors,
}: {
  children: React.ReactNode;
  styles: ReturnType<typeof makeStyles>;
  colors: ColorPalette;
}) {
  return (
    <SafeAreaView style={styles.container}>
      <View style={styles.centered}>{children}</View>
    </SafeAreaView>
  );
}

const makeStyles = (colors: ColorPalette) => StyleSheet.create({
  container: { flex: 1, backgroundColor: colors.background },
  flex: { flex: 1 },
  scrollContent: { paddingHorizontal: spacing.xl, paddingTop: spacing.xl, paddingBottom: spacing.xxxl, gap: spacing.md },
  eyebrow: {},
  sourceBlock: { gap: spacing.sm },
  sourceLabel: { ...typography.eyebrow, fontSize: 10, color: colors.textMuted },
  sourceRow: { gap: spacing.sm, paddingVertical: spacing.xs },
  sourceThumbWrap: {},
  sourceThumb: {
    width: 84,
    height: 112,
    borderRadius: radii.sm,
    backgroundColor: colors.surfaceAlt,
    borderWidth: 1,
    borderColor: colors.borderLight,
  },
  sourcePdf: { alignItems: "center", justifyContent: "center", gap: spacing.xs },
  sourcePdfText: { ...typography.caption, color: colors.textMuted, fontSize: 10 },
  title: { ...typography.displaySerifItalic, fontSize: 26, lineHeight: 32, color: colors.text },
  subtitle: { ...typography.body, color: colors.textSecondary, fontSize: 14, lineHeight: 21 },
  confidenceBadge: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.sm,
    backgroundColor: colors.warningBg,
    borderRadius: radii.md,
    paddingVertical: spacing.sm,
    paddingHorizontal: spacing.md,
  },
  confidenceText: { ...typography.caption, color: colors.warningDark, fontSize: 13 },
  problem: {
    backgroundColor: colors.card,
    borderWidth: 1,
    borderColor: colors.borderLight,
    borderRadius: radii.lg,
    padding: spacing.lg,
    gap: spacing.sm,
  },
  problemNum: { ...typography.eyebrow, fontSize: 10, color: colors.textMuted },
  // The problem the student picked as wrong.
  problemTarget: { borderWidth: 2, borderColor: colors.primary },
  tiles: { flexDirection: "row", flexWrap: "wrap", gap: spacing.sm },
  tile: {
    width: "31%",
    minHeight: 72,
    alignItems: "center",
    justifyContent: "center",
    gap: 4,
    paddingHorizontal: spacing.xs,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.md,
    backgroundColor: colors.card,
  },
  tileNum: { ...typography.displaySerifItalic, fontSize: 24, lineHeight: 28, color: colors.text },
  tileAnswer: { ...typography.caption, fontSize: 12, color: colors.textSecondary, maxWidth: "100%" },
  tileNoAnswer: { color: colors.textMuted, fontStyle: "italic" },
  chips: { flexDirection: "row", flexWrap: "wrap", gap: spacing.xs },
  chip: {
    minHeight: 36,
    justifyContent: "center",
    paddingHorizontal: spacing.md,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: 999,
    backgroundColor: colors.card,
  },
  chipText: { ...typography.caption, fontSize: 13, color: colors.textSecondary },
  emptyStep: { ...typography.body, color: colors.textMuted, fontSize: 14, fontStyle: "italic" },
  answer: { ...typography.bodyBold, fontSize: 14, color: colors.text, marginTop: spacing.xs },
  editField: {
    ...typography.body,
    fontSize: 14,
    color: colors.text,
    backgroundColor: colors.inputBg,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.sm,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm,
  },
  // Fix mode: a subtle primary tint so every editable line reads as tappable.
  editFieldFix: { borderColor: colors.primary, backgroundColor: colors.primaryBg },
  fixHint: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.sm,
    backgroundColor: colors.primaryBg,
    borderWidth: 1,
    borderColor: colors.primaryLight,
    borderRadius: radii.md,
    paddingVertical: spacing.sm,
    paddingHorizontal: spacing.md,
  },
  fixHintText: { ...typography.bodyBold, fontSize: 14, color: colors.primaryDark, flex: 1 },
  stepCard: {
    marginTop: spacing.lg,
    backgroundColor: colors.card,
    borderWidth: 1,
    borderColor: colors.borderLight,
    borderRadius: radii.lg,
    padding: spacing.lg,
    gap: spacing.md,
  },
  stepTitle: { ...typography.displaySerifItalic, fontSize: 22, lineHeight: 26, color: colors.text },
  stepBody: { ...typography.body, fontSize: 14, lineHeight: 20, color: colors.textSecondary, marginTop: -spacing.xs },
  // Compact text-style actions under the tiles — still ≥44pt tall.
  textAction: { minHeight: 44, alignItems: "center", justifyContent: "center", paddingHorizontal: spacing.md },
  secondaryActionLink: { ...typography.bodyBold, fontSize: 14, color: colors.textSecondary, textDecorationLine: "underline" },
  dismissText: { ...typography.caption, fontSize: 13, color: colors.textMuted },
  noteField: { minHeight: 84, textAlignVertical: "top" },
  noteMeta: { ...typography.caption, fontSize: 12, color: colors.textMuted, marginTop: -spacing.xs },
  answerRow: { gap: spacing.xs, marginTop: spacing.xs },
  answerLabel: { ...typography.eyebrow, fontSize: 10, color: colors.textMuted },
  answerField: { ...typography.bodyBold },
  nextCard: {
    marginTop: spacing.lg,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm + 4,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.primaryLight,
    backgroundColor: colors.primaryBg,
    gap: 4,
  },
  nextTitle: { ...typography.body, fontSize: 14, fontWeight: "600", color: colors.primaryDark },
  nextBody: { ...typography.body, fontSize: 13, lineHeight: 19, color: colors.primaryDark },
  actions: { gap: spacing.md, marginTop: spacing.lg },
  flagError: { ...typography.body, fontSize: 13, color: colors.error },
  flagHint: { ...typography.caption, color: colors.textMuted, fontSize: 12, textAlign: "center" },

  centered: {
    flex: 1,
    justifyContent: "center",
    alignItems: "center",
    paddingHorizontal: spacing.xxxl,
    gap: spacing.md,
  },
  doneTitle: {
    ...typography.displaySerifItalic,
    fontSize: 24,
    lineHeight: 28,
    color: colors.text,
    marginTop: spacing.sm,
  },
  bodyText: { ...typography.body, color: colors.textSecondary, textAlign: "center", fontSize: 14 },
  retakeOffer: {
    alignSelf: "stretch",
    marginTop: spacing.xl,
    paddingTop: spacing.xl,
    borderTopWidth: 1,
    borderTopColor: colors.borderLight,
    gap: spacing.md,
  },
  retakeTitle: { ...typography.displaySerifItalic, fontSize: 20, lineHeight: 24, color: colors.text, textAlign: "center" },
});

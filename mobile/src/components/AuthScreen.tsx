import { useEffect, useMemo, useRef, useState } from "react";
import {
  ActivityIndicator,
  Animated,
  KeyboardAvoidingView,
  Linking,
  Platform,
  StyleSheet,
  Text,
  TextInput,
  TouchableOpacity,
  View,
} from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";
import { LinearGradient } from "expo-linear-gradient";
import { Ionicons } from "@expo/vector-icons";
import Slider from "@react-native-community/slider";
import * as Haptics from "expo-haptics";
import { AnimatedPressable } from "./AnimatedPressable";
import { Eyebrow } from "./Eyebrow";
import { LoginForm } from "./LoginForm";
import { useFadeInUp } from "../hooks/useFadeInUp";
import { checkEmail, register, saveTokens, saveUserName } from "../services/api";
import { errorMessage } from "../utils/errorMessage";
import { normalizeJoinCode } from "../utils/joinCode";
import { LEGAL_URLS } from "../constants/legal";
import { useColors, useGradients, spacing, radii, typography, gradients, type ColorPalette } from "../theme";

interface AuthScreenProps {
  /** Called on successful auth. `justRegistered` is true only when
   *  the user just created an account, so the caller can present
   *  the post-signup paywall. */
  onAuth: (justRegistered?: boolean) => void;
  /** Called when a teacher/admin signs in (detected via an MFA challenge,
   *  which is teacher/admin-only) — they're routed to the web-app gate. */
  onTeacherGate: () => void;
  defaultToRegister?: boolean;
}

const MIN_AGE = 13;
const MAX_AGE = 99;
const DEFAULT_AGE = 13;
const TOTAL_STEPS = 3;

// Derive backend grade_level from age. Three buckets match the old grade picker.
function ageToGradeLevel(age: number): number {
  if (age <= 14) return 8;   // middle school (6-8)
  if (age <= 18) return 12;  // high school (9-12)
  return 16;                  // college / adult
}

type RegisterStep = "name" | "age" | "credentials";

export function AuthScreen({ onAuth, onTeacherGate, defaultToRegister = false }: AuthScreenProps) {
  const [isLogin, setIsLogin] = useState(!defaultToRegister);
  const [registerStep, setRegisterStep] = useState<RegisterStep>("name");

  // Form state
  const [name, setName] = useState("");
  const [age, setAge] = useState<number>(DEFAULT_AGE);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [joinCode, setJoinCode] = useState("");
  // Required "I agree to the Terms and Privacy Policy"; the API refuses
  // a signup without it and records the version agreed to.
  const [agreed, setAgreed] = useState(false);
  const [showPassword, setShowPassword] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleNameNext = () => {
    if (!name.trim()) return;
    setError(null);
    Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Light);
    setRegisterStep("age");
  };

  const handleAgeNext = () => {
    setError(null);
    Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Light);
    setRegisterStep("credentials");
  };

  const handleRegisterSubmit = async () => {
    if (!email || !password) return;
    setError(null);

    if (password.length < 8) {
      setError("Password must be at least 8 characters");
      return;
    }

    // Veradic is invite-only: a student account needs the class code from
    // their teacher (the API refuses signups without one).
    const code = normalizeJoinCode(joinCode);
    if (!code) {
      setError("Enter the class code from your teacher to create an account.");
      return;
    }

    setLoading(true);
    try {
      const normalizedEmail = email.trim().toLowerCase();
      const { available } = await checkEmail(normalizedEmail);
      if (!available) throw new Error("This email is already registered");
      const gradeLevel = ageToGradeLevel(age);
      const resp = await register(normalizedEmail, password, name.trim(), gradeLevel, code, agreed);
      await saveTokens(resp.access_token, resp.refresh_token);
      await saveUserName(name.trim());
      Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success);
      onAuth(true);
    } catch (e) {
      setError(errorMessage(e));
      Haptics.notificationAsync(Haptics.NotificationFeedbackType.Error);
    } finally {
      setLoading(false);
    }
  };

  const switchMode = () => {
    setIsLogin(!isLogin);
    setRegisterStep("name");
    setError(null);
  };

  const stepNumber =
    registerStep === "name" ? 1 :
    registerStep === "age" ? 2 : 3;

  // ── Login ──────────────────────────────────────────────
  if (isLogin) {
    return <LoginForm onAuth={onAuth} onTeacherGate={onTeacherGate} onSwitchToRegister={switchMode} />;
  }

  // ── Register Step 1: Name ──────────────────────────────
  if (registerStep === "name") {
    return <NameStep
      name={name}
      onNameChange={setName}
      onNext={handleNameNext}
      onSwitch={switchMode}
      stepNumber={stepNumber}
    />;
  }

  // ── Register Step 2: Age ───────────────────────────────
  if (registerStep === "age") {
    return <AgeStep
      name={name}
      age={age}
      onAgeChange={setAge}
      onNext={handleAgeNext}
      onBack={() => setRegisterStep("name")}
      stepNumber={stepNumber}
    />;
  }

  // ── Register Step 3: Credentials ───────────────────────
  return <CredentialsStep
    name={name}
    email={email}
    onEmailChange={setEmail}
    password={password}
    onPasswordChange={setPassword}
    joinCode={joinCode}
    onJoinCodeChange={setJoinCode}
    agreed={agreed}
    onToggleAgreed={() => setAgreed(!agreed)}
    showPassword={showPassword}
    onTogglePassword={() => setShowPassword(!showPassword)}
    loading={loading}
    error={error}
    onSubmit={handleRegisterSubmit}
    onBack={() => setRegisterStep("age")}
    onSwitch={switchMode}
    stepNumber={stepNumber}
  />;
}

/* ── Step 1: Name ─────────────────────────────────────────── */

function NameStep({ name, onNameChange, onNext, onSwitch, stepNumber }: {
  name: string;
  onNameChange: (v: string) => void;
  onNext: () => void;
  onSwitch: () => void;
  stepNumber: number;
}) {
  const colors = useColors();
  const gradients = useGradients();
  const styles = useMemo(() => makeStyles(colors), [colors]);
  const headerAnim = useFadeInUp(0, 500);
  const inputAnim = useFadeInUp(200, 500);
  const buttonAnim = useFadeInUp(400, 500);

  return (
    <SafeAreaView style={styles.container}>
      <KeyboardAvoidingView
        style={styles.inner}
        behavior={Platform.OS === "ios" ? "padding" : "height"}
      >
        <Animated.View style={[styles.header, headerAnim]}>
          <Eyebrow style={styles.stepEyebrow}>Step {stepNumber} of {TOTAL_STEPS}</Eyebrow>
          <Text style={styles.title}>What should we{"\n"}call you?</Text>
        </Animated.View>

        <Animated.View style={[styles.form, inputAnim]}>
          <View style={styles.inputWrap}>
            <Ionicons name="person-outline" size={18} color={colors.textMuted} style={styles.inputIcon} />
            <TextInput
              style={styles.input}
              value={name}
              onChangeText={onNameChange}
              placeholder="Your first name"
              autoCapitalize="words"
              autoFocus
              placeholderTextColor={colors.textMuted}
              returnKeyType="next"
              onSubmitEditing={onNext}
            />
          </View>

          {name.trim() ? (
            <Animated.Text style={[styles.namePreview, buttonAnim]}>
              We'll say: Hi, {name.trim()}! 👋
            </Animated.Text>
          ) : null}

          <AnimatedPressable
            style={!name.trim() && styles.buttonDisabled}
            onPress={onNext}
            disabled={!name.trim()}
            scaleDown={0.97}
          >
            <LinearGradient
              colors={gradients.primary}
              start={{ x: 0, y: 0 }}
              end={{ x: 1, y: 0 }}
              style={styles.primaryButton}
            >
              <Text style={styles.primaryButtonText}>Continue</Text>
            </LinearGradient>
          </AnimatedPressable>
        </Animated.View>

        <TouchableOpacity onPress={onSwitch} style={styles.switchButton}>
          <Text style={styles.switchText}>
            Already have an account?{" "}
            <Text style={styles.switchTextBold}>Sign In</Text>
          </Text>
        </TouchableOpacity>
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}

/* ── Step 2: Age ─────────────────────────────────────────── */

function AgeStep({ name, age, onAgeChange, onNext, onBack, stepNumber }: {
  name: string;
  age: number;
  onAgeChange: (n: number) => void;
  onNext: () => void;
  onBack: () => void;
  stepNumber: number;
}) {
  const colors = useColors();
  const gradients = useGradients();
  const styles = useMemo(() => makeStyles(colors), [colors]);
  const headerAnim = useFadeInUp(0, 400);
  const pickerAnim = useFadeInUp(150, 400);
  const buttonAnim = useFadeInUp(300, 400);

  return (
    <SafeAreaView style={styles.container}>
      <KeyboardAvoidingView
        style={styles.inner}
        behavior={Platform.OS === "ios" ? "padding" : "height"}
      >
        <AnimatedPressable onPress={onBack} style={styles.backButton}>
          <Ionicons name="chevron-back" size={20} color={colors.primary} />
          <Text style={styles.backText}>Back</Text>
        </AnimatedPressable>

        <Animated.View style={[styles.header, headerAnim]}>
          <Eyebrow style={styles.stepEyebrow}>Step {stepNumber} of {TOTAL_STEPS}</Eyebrow>
          <Text style={styles.title}>How old are you,{"\n"}{name.trim()}?</Text>
        </Animated.View>

        <Animated.View style={[styles.ageDisplayWrap, pickerAnim]}>
          <Text style={styles.ageNumber}>{age}</Text>
          <Text style={styles.ageUnit}>years old</Text>
        </Animated.View>

        <Animated.View style={[styles.sliderWrap, pickerAnim]}>
          <Slider
            style={styles.slider}
            minimumValue={MIN_AGE}
            maximumValue={MAX_AGE}
            step={1}
            value={age}
            onValueChange={(v) => {
              const next = Math.round(v);
              if (next !== age) {
                onAgeChange(next);
                Haptics.selectionAsync();
              }
            }}
            minimumTrackTintColor={colors.primary}
            maximumTrackTintColor={colors.border}
            thumbTintColor={colors.primary}
          />
          <View style={styles.sliderLabels}>
            <Text style={styles.sliderLabel}>{MIN_AGE}</Text>
            <Text style={styles.sliderLabel}>{MAX_AGE}</Text>
          </View>
        </Animated.View>

        <Animated.View style={buttonAnim}>
          <AnimatedPressable
            style={{ marginTop: spacing.xxl }}
            onPress={onNext}
            scaleDown={0.97}
          >
            <LinearGradient
              colors={gradients.primary}
              start={{ x: 0, y: 0 }}
              end={{ x: 1, y: 0 }}
              style={styles.primaryButton}
            >
              <Text style={styles.primaryButtonText}>Continue</Text>
            </LinearGradient>
          </AnimatedPressable>
        </Animated.View>
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}

/* ── Step 3: Credentials ──────────────────────────────────── */

function CredentialsStep({ name, email, onEmailChange, password, onPasswordChange, joinCode, onJoinCodeChange, agreed, onToggleAgreed, showPassword, onTogglePassword, loading, error, onSubmit, onBack, onSwitch, stepNumber }: {
  name: string;
  email: string;
  onEmailChange: (v: string) => void;
  password: string;
  onPasswordChange: (v: string) => void;
  joinCode: string;
  onJoinCodeChange: (v: string) => void;
  agreed: boolean;
  onToggleAgreed: () => void;
  showPassword: boolean;
  onTogglePassword: () => void;
  loading: boolean;
  error: string | null;
  onSubmit: () => void;
  onBack: () => void;
  onSwitch: () => void;
  stepNumber: number;
}) {
  const colors = useColors();
  const gradients = useGradients();
  const styles = useMemo(() => makeStyles(colors), [colors]);
  const headerAnim = useFadeInUp(0, 400);
  const formAnim = useFadeInUp(200, 400);
  const emailRef = useRef<TextInput>(null);

  // Defer keyboard popup until the fade-in/bounce settles. Without this,
  // the header bounces in (Easing.back) at the same time KeyboardAvoidingView
  // shoves it upward as the keyboard rises — looks janky on iOS.
  useEffect(() => {
    const t = setTimeout(() => emailRef.current?.focus(), 500);
    return () => clearTimeout(t);
  }, []);

  return (
    <SafeAreaView style={styles.container}>
      <KeyboardAvoidingView
        style={styles.inner}
        behavior={Platform.OS === "ios" ? "padding" : "height"}
      >
        <AnimatedPressable onPress={onBack} style={styles.backButton}>
          <Ionicons name="chevron-back" size={20} color={colors.primary} />
          <Text style={styles.backText}>Back</Text>
        </AnimatedPressable>

        <Animated.View style={[styles.header, headerAnim]}>
          <Eyebrow style={styles.stepEyebrow}>Step {stepNumber} of {TOTAL_STEPS}</Eyebrow>
          <Text style={styles.title}>Almost there,{"\n"}{name.trim()}!</Text>
        </Animated.View>

        <Animated.View style={[styles.form, formAnim]}>
          <View style={styles.inputWrap}>
            <Ionicons name="mail-outline" size={18} color={colors.textMuted} style={styles.inputIcon} />
            <TextInput
              ref={emailRef}
              style={styles.input}
              value={email}
              onChangeText={onEmailChange}
              placeholder="Email"
              autoCapitalize="none"
              keyboardType="email-address"
              placeholderTextColor={colors.textMuted}
            />
          </View>

          <View style={styles.inputWrap}>
            <Ionicons name="lock-closed-outline" size={18} color={colors.textMuted} style={styles.inputIcon} />
            <TextInput
              style={styles.input}
              value={password}
              onChangeText={onPasswordChange}
              placeholder="Password (8+ characters)"
              secureTextEntry={!showPassword}
              placeholderTextColor={colors.textMuted}
            />
            <TouchableOpacity
              style={styles.eyeButton}
              onPress={onTogglePassword}
              hitSlop={{ top: 10, bottom: 10, left: 10, right: 10 }}
            >
              <Ionicons
                name={showPassword ? "eye-off-outline" : "eye-outline"}
                size={20}
                color={colors.primary}
              />
            </TouchableOpacity>
          </View>

          <View style={styles.inputWrap}>
            <Ionicons name="school-outline" size={18} color={colors.textMuted} style={styles.inputIcon} />
            <TextInput
              style={styles.input}
              value={joinCode}
              onChangeText={(v) => onJoinCodeChange(v.toUpperCase())}
              placeholder="Class code"
              autoCapitalize="characters"
              autoCorrect={false}
              placeholderTextColor={colors.textMuted}
            />
          </View>
          <Text style={styles.joinHint}>
            Your teacher gives you this code. Don't have one? Ask your teacher.
          </Text>

          <TouchableOpacity
            style={styles.agreeRow}
            onPress={onToggleAgreed}
            accessibilityRole="checkbox"
            accessibilityState={{ checked: agreed }}
          >
            <Ionicons
              name={agreed ? "checkbox" : "square-outline"}
              size={22}
              color={agreed ? colors.primary : colors.textMuted}
            />
            <Text style={styles.agreeText}>
              I agree to the{" "}
              <Text style={styles.agreeLink} onPress={() => Linking.openURL(LEGAL_URLS.terms)}>Terms of Service</Text>
              {" "}and{" "}
              <Text style={styles.agreeLink} onPress={() => Linking.openURL(LEGAL_URLS.privacy)}>Privacy Policy</Text>.
            </Text>
          </TouchableOpacity>

          {error && <ErrorRow message={error} />}

          <AnimatedPressable
            style={(loading || !email || !password || !agreed) && styles.buttonDisabled}
            onPress={onSubmit}
            disabled={loading || !email || !password || !agreed}
            scaleDown={0.97}
          >
            <LinearGradient
              colors={gradients.primary}
              start={{ x: 0, y: 0 }}
              end={{ x: 1, y: 0 }}
              style={styles.primaryButton}
            >
              {loading ? (
                <ActivityIndicator color={colors.textOnPrimary} />
              ) : (
                <Text style={styles.primaryButtonText}>Create Account</Text>
              )}
            </LinearGradient>
          </AnimatedPressable>
        </Animated.View>

        <TouchableOpacity onPress={onSwitch} style={styles.switchButton}>
          <Text style={styles.switchText}>
            Already have an account?{" "}
            <Text style={styles.switchTextBold}>Sign In</Text>
          </Text>
        </TouchableOpacity>
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}

/* ── Shared Components ──────────────────────────────────── */

function ErrorRow({ message }: { message: string }) {
  const colors = useColors();
  const gradients = useGradients();
  const styles = useMemo(() => makeStyles(colors), [colors]);
  return (
    <View style={styles.errorWrap}>
      <Ionicons name="alert-circle" size={16} color={colors.error} />
      <Text style={styles.error}>{message}</Text>
    </View>
  );
}

/* ── Styles ─────────────────────────────────────────────── */

const makeStyles = (colors: ColorPalette) => StyleSheet.create({
  container: {
    flex: 1,
    backgroundColor: colors.background,
  },
  inner: {
    flex: 1,
    justifyContent: "center",
    paddingHorizontal: spacing.xxl + 4,
  },
  scrollContent: {
    paddingHorizontal: spacing.xxl + 4,
    paddingBottom: 40,
  },

  // Header
  header: {
    alignItems: "center",
    marginBottom: spacing.xxl + 4,
  },
  title: {
    ...typography.displaySerifItalic,
    fontSize: 32,
    lineHeight: 38,
    color: colors.text,
    textAlign: "center",
    marginBottom: spacing.sm,
  },
  stepEyebrow: {
    marginBottom: spacing.lg,
  },
  subtitle: {
    ...typography.body,
    fontSize: 15,
    color: colors.textSecondary,
    textAlign: "center",
  },
  joinHint: {
    ...typography.caption,
    color: colors.textMuted,
    marginTop: -spacing.sm,
    paddingHorizontal: spacing.xs,
  },
  agreeRow: {
    flexDirection: "row",
    alignItems: "flex-start",
    gap: spacing.sm,
    paddingHorizontal: spacing.xs,
  },
  agreeText: {
    ...typography.caption,
    flex: 1,
    color: colors.textSecondary,
    lineHeight: 20,
  },
  agreeLink: {
    color: colors.primary,
    fontWeight: "600",
    textDecorationLine: "underline",
  },

  // Form
  form: {
    gap: 14,
  },
  inputWrap: {
    flexDirection: "row",
    alignItems: "center",
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.md,
    backgroundColor: colors.inputBg,
  },
  inputIcon: {
    marginLeft: 14,
  },
  input: {
    flex: 1,
    paddingVertical: 14,
    paddingHorizontal: 14,
    fontSize: 16,
    fontWeight: "400",
    // typography.body declares lineHeight: 24 which makes iOS TextInput
    // render the glyph low inside the line box, so the text looks shifted
    // down relative to the leading icon. Tightening lineHeight + disabling
    // includeFontPadding centres the glyph cleanly.
    lineHeight: 20,
    includeFontPadding: false,
    textAlignVertical: "center",
    color: colors.text,
  },
  eyeButton: {
    paddingHorizontal: 16,
    paddingVertical: 14,
  },

  // Name preview
  namePreview: {
    ...typography.body,
    color: colors.textSecondary,
    textAlign: "center",
    fontSize: 14,
    marginBottom: spacing.xs,
  },

  // Buttons
  primaryButton: {
    borderRadius: radii.md,
    padding: spacing.lg,
    alignItems: "center",
  },
  primaryButtonText: {
    color: colors.textOnPrimary,
    ...typography.button,
  },
  buttonDisabled: { opacity: 0.4 },

  // Switch mode
  switchButton: {
    marginTop: spacing.xl,
    alignItems: "center",
  },
  switchText: {
    color: colors.textSecondary,
    fontSize: 15,
  },
  switchTextBold: {
    color: colors.primary,
    fontWeight: "600",
  },

  // Back
  backButton: {
    alignSelf: "flex-start",
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.xs,
    paddingVertical: spacing.lg,
    marginBottom: spacing.sm,
  },
  backText: { color: colors.primary, ...typography.bodyBold },

  // Error
  errorWrap: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.sm,
    justifyContent: "center",
  },
  error: { color: colors.error, fontSize: 14 },

  // Age picker (slider)
  ageDisplayWrap: {
    alignItems: "center",
    paddingVertical: spacing.lg,
  },
  ageNumber: {
    ...typography.displaySerif,
    fontSize: 96,
    lineHeight: 100,
    color: colors.primary,
  },
  ageUnit: {
    ...typography.body,
    color: colors.textSecondary,
    fontSize: 14,
    marginTop: spacing.xs,
  },
  sliderWrap: {
    paddingHorizontal: spacing.sm,
    marginTop: spacing.md,
  },
  slider: {
    width: "100%",
    height: 40,
  },
  sliderLabels: {
    flexDirection: "row",
    justifyContent: "space-between",
    paddingHorizontal: spacing.sm,
    marginTop: -spacing.xs,
  },
  sliderLabel: {
    ...typography.caption,
    color: colors.textMuted,
    fontSize: 12,
  },
});

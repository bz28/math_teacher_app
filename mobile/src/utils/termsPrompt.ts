import { Alert, Linking } from "react-native";
import { acceptTerms } from "../services/api";
import { LEGAL_URLS } from "../constants/legal";

/**
 * The mobile version of the web's one-time "we've updated our terms"
 * screen: for a user whose recorded agreement is older or missing, ask
 * once on landing. It can't be dismissed without agreeing; "Read the
 * policy" opens it and asks again on return.
 */
export function promptForTermsIfNeeded(needed: boolean): void {
  if (!needed) return;
  const ask = () =>
    Alert.alert(
      "Before you continue",
      "Your school uses Veradic for homework. By continuing, you agree to our Terms of Service and Privacy Policy.",
      [
        {
          text: "Read the policy",
          onPress: () => {
            Linking.openURL(LEGAL_URLS.privacy).catch(() => {});
            setTimeout(ask, 600);
          },
        },
        { text: "Continue", onPress: () => void acceptTerms().catch(() => setTimeout(ask, 600)) },
      ],
      { cancelable: false },
    );
  ask();
}

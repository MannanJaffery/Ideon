import * as React from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { isDefaultProfile, useProfile } from "./queries";

/**
 * First-login onboarding: when the profile is still the server default, send the user to /profile once
 * per session so feasibility and weights can be personalised. They can freely navigate away afterwards.
 */
export function useOnboardingRedirect(): void {
  const { data } = useProfile();
  const navigate = useNavigate();
  const location = useLocation();
  const done = React.useRef(false);

  React.useEffect(() => {
    if (done.current || !data) return;
    done.current = true;
    if (isDefaultProfile(data) && location.pathname !== "/profile") {
      navigate("/profile", { replace: true, state: { onboarding: true } });
    }
  }, [data, location.pathname, navigate]);
}

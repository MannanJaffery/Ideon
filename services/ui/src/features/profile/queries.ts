import { useQuery } from "@tanstack/react-query";
import { api, type StudentProfile } from "../../api";

export const profileKey = ["profile"] as const;
export const weightsKey = ["profile", "weights"] as const;

export const useProfile = () => useQuery({ queryKey: profileKey, queryFn: api.getProfile });
export const useGoalWeights = () => useQuery({ queryKey: weightsKey, queryFn: api.getGoalWeights });

/** A brand-new account has the server default profile: no skills, no interests, version 1. */
export function isDefaultProfile(p?: StudentProfile | null): boolean {
  if (!p) return false;
  return (p.profile_version ?? 1) <= 1 && p.skills.length === 0 && p.interests.length === 0;
}

export const totalAvailableHours = (p: Pick<StudentProfile, "hours_per_week" | "weeks_available" | "team_size">) =>
  Math.max(0, (Number(p.hours_per_week) || 0) * (Number(p.weeks_available) || 0) * (Number(p.team_size) || 0));

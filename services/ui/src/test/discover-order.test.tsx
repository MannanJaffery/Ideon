import { screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { DiscoverResult } from "../api";
import { DiscoverResults } from "../features/discover/DiscoverPage";
import { verdict } from "./fixtures";
import { renderWithProviders } from "./utils";

const idea = (id: string, title: string, label: "GO" | "PIVOT" | "NO-GO", score: number) => ({
  idea_id: id,
  title,
  text: `${title} text`,
  evidence_ids: [],
  estimated_hours: 40,
  debate_log: [],
  verdict: { ...verdict(), idea_id: id, verdict: label, score },
});

describe("DiscoverResults ordering", () => {
  it("lists better verdicts first even when a gate-failed NO-GO has a higher score", () => {
    const result = {
      niches: [],
      ideas: [idea("a", "Alpha", "NO-GO", 70.5), idea("b", "Bravo", "PIVOT", 63.5), idea("c", "Charlie", "GO", 71)],
    } as unknown as DiscoverResult;
    renderWithProviders(<DiscoverResults result={result} />);
    const titles = screen.getAllByTestId("idea-card").map((c) => within(c).getByRole("heading", { level: 3 }).textContent);
    expect(titles).toEqual(["Charlie", "Bravo", "Alpha"]);
  });
});

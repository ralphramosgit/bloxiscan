import type { Metadata } from "next";
import { Results } from "@/components/results/Results";

export const metadata: Metadata = {
  title: "Results",
  description: "Every object scanned with Bloxiscan, with the numbers from each step of the pipeline.",
};

export default function ResultsPage() {
  return (
    <div className="wrap">
      <Results />
    </div>
  );
}

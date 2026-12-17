import type { Metadata } from "next";
import { Suspense } from "react";
import { ObjectFolder } from "@/components/results/ObjectFolder";

export const metadata: Metadata = {
  title: "Object folder",
  description: "One scan, step by step: pictures before and after each computer vision step, the numbers and the files.",
};

export default function ObjectPage() {
  return (
    <div className="wrap">
      {/* which scan to show is in the address (?id=), so it is only known in the browser */}
      <Suspense>
        <ObjectFolder />
      </Suspense>
    </div>
  );
}

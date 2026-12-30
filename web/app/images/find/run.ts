/** One product's progress and result, as find_image.py reports it. */
export type Run = {
  status: "running" | "done" | "none" | "error";
  step: "search" | "screen" | "judge" | "confirm" | "watermark";
  found: number | null;
  matched: number | null;
  reason?: string;
  check?: boolean;
  seen?: { variant?: string | null; size?: string | null; pack?: number | null };
  flags?: { label: string; why: string }[];
};

export const STEPS: Run["step"][] = ["search", "screen", "judge", "confirm", "watermark"];

export function stepText(step: Run["step"], run: Run): string {
  switch (step) {
    case "search":
      return run.found === null ? "Looking for photos" : `Found ${run.found} photos`;
    case "screen":
      return run.matched === null
        ? "Looking for this product"
        : `Looked for this product: ${run.matched} possible`;
    case "judge":
      return "Reading the labels up close";
    case "confirm":
      return "Checking the best photo";
    case "watermark":
      return "Adding the logo";
  }
}

/**
 * What the pages say about robot skills and arms. `scripts/make_files.py` decides all of it, with the
 * same rules as the command line. Nothing here works out whether a skill suits an arm.
 */
import listing from "#lib/listing.json";

type Level = "verified" | "unreliable" | "untested" | "not compatible";

export type Fit = {
  arm: string;
  level: Level;
  rank: number;
  checks: { name: string; ok: boolean; text: string }[];
  simulation: string | null;
  real: string | null;
  results: { simulated: boolean; with: string; text: string; date: string }[];
};

/** What the index and a skill's own files both say. */
type Common = {
  name: string;
  version: string;
  kind: "coded" | "learned";
  description: string;
  tags: string[];
  license: string;
  source: string;
};

export type BuiltIn = Common & {
  about: string | null;
  command: string;
  clip: boolean;
  setup: string | null;
  warning: string | null;
  simulated: boolean;
  needs: string[];
  options: { name: string; help: string; default: string | null; allowed: string | null }[];
  fits: Fit[];
};

export type Shared = Common & {
  author: string;
  repository: string;
  gone: string | null;
  versions: { version: string; gone: string | null }[];
};

export type Arm = {
  name: string;
  title: string;
  joints: number;
  gripper: string;
  opens_mm: number;
  lifts_g: number;
  lifts_source: "estimated" | "measured" | "manufacturer";
  reach_cm: number[] | null;
  real: boolean;
  picture: boolean;
  origin: { kind: string; by: string; name: string; link: string } | null;
};

export const builtIn = listing.skills as BuiltIn[];
export const shared = listing.shared as Shared[];
export const arms = listing.arms as Arm[];

export const authors = [...new Set(shared.map((skill) => skill.author))];

export const titleOfArm = (name: string) => arms.find((arm) => arm.name === name)?.title ?? name;

/** Strangers write the index. So a link in it has to be one to the web, or the site isn't built. */
export function https(link: string): string {
  if (new URL(link).protocol !== "https:") throw new Error(`This link isn't safe: ${link}`);
  return link;
}

export const fitting = (fits: Fit[]) => fits.filter((fit) => fit.level !== "not compatible");

/** Whether it fits, in few words. */
export const VERDICTS: Record<Level, string> = {
  verified: "Verified",
  unreliable: "Fits, but unreliable",
  untested: "Fits",
  "not compatible": "Not compatible",
};

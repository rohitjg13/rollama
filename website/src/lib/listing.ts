/**
 * What the pages say about robot skills and arms. `scripts/make_files.py` decides all of it, with the
 * same rules as the command line. Nothing here works out whether a skill suits an arm.
 */
import index from "../../../registry/index.json";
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
  reported?: Reported[];
};

/** What others say. Nobody has checked it. */
export type Reported = { simulated: boolean; people: number; text: string };

/** An arm that someone has described themselves, and never one of ours. */
export type OwnArm = { name: string; version: string; by: string; reported: Reported[] };

/** What people see of a skill first. */
type Common = {
  name: string;
  version: string;
  kind: string;
  description: string;
  tags: string[];
  license: string;
  source: string;
};

/** What the skill asks for, next to what each arm has. */
export type Compared = {
  setup: string | null;
  warning: string | null;
  simulated: boolean;
  needs: string[];
  options: { name: string; help: string; default: string | null; allowed: string | null }[];
  fits: Fit[];
  ownArms?: OwnArm[];
};

export type BuiltIn = Common & Compared & { about: string | null; command: string; clip: boolean };

export type Shared = Common & {
  author: string;
  repository: string;
  gone: string | null;
  versions: { version: string; gone: string | null }[];
  /** Nothing if make_files.py hasn't seen this version yet. */
  compared?: Compared;
};

/** What we need of `registry/index.json`. src/ropaca/schemas/registry.py checks it. */
type Entry = {
  name: string;
  version: string;
  source: string;
  commit: string;
  manifest: { kind: string; description: string; tags?: string[]; license: string };
  withdrawn?: string;
};
type Revoked = { name: string; versions?: string[]; reason: string };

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

const reported = listing.reported as Record<string, Record<string, Reported[]>>;
const withReported = (version: string, fits: Fit[]) =>
  fits.map((fit) => ({ ...fit, reported: reported[version]?.[fit.arm] }));

/** Their names are `priya/my-arm/1.0.0`, and ours have no slash. */
const ownArms = (skill: string): OwnArm[] =>
  Object.entries(reported[skill] ?? {})
    .filter(([arm]) => arm.includes("/"))
    .map(([arm, reported]) => {
      const [by, name, version] = arm.split("/");
      return { by, name, version, reported };
    });

export const builtIn = (listing.skills as BuiltIn[]).map((skill) => ({
  ...skill,
  fits: withReported(`${skill.name} ${skill.version}`, skill.fits),
  ownArms: ownArms(`${skill.name} ${skill.version}`),
}));
const compared = listing.shared as Record<string, Compared>;
const entries = index.skills as Entry[];
const revoked = index.revoked as Revoked[];

function whyNot({ name, version, withdrawn }: Entry): string | null {
  const harm = revoked.find((bad) => bad.name === name && (bad.versions?.includes(version) ?? true));
  if (harm) return `Revoked, because it does harm: ${harm.reason}`;
  return withdrawn ? `Withdrawn by its author: ${withdrawn}` : null;
}

/** From the index itself, so that a new skill gets its page as soon as it is there. */
export const shared: Shared[] = [...new Set(entries.map((entry) => entry.name))].map((name) => {
  // The index has the oldest version first.
  const all = entries.filter((entry) => entry.name === name).reverse();
  const shown = all.find((entry) => !whyNot(entry)) ?? all[0];
  const { kind, description, license, tags = [] } = shown.manifest;
  const version = `${name} ${shown.version}`;
  const known = compared[version];
  return {
    name,
    version: shown.version,
    kind,
    description,
    license,
    tags,
    author: name.split("/")[0],
    repository: shown.source,
    source: `${shown.source}/tree/${shown.commit}`,
    gone: whyNot(shown),
    versions: all.map((entry) => ({ version: entry.version, gone: whyNot(entry) })),
    compared: known && { ...known, fits: withReported(version, known.fits), ownArms: ownArms(version) },
  };
});
export const arms = listing.arms as Arm[];

export const authors = [...new Set(shared.map((skill) => skill.author))];

const KINDS: Record<string, string> = { coded: "Code", learned: "A neural network" };
export const madeWith = (kind: string) => KINDS[kind] ?? kind;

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

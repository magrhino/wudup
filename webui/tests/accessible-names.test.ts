import { readdirSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const sourceRoot = join(dirname(dirname(fileURLToPath(import.meta.url))), "src");

function openingTags(name: string): Array<{ file: string; tag: string }> {
  return readdirSync(sourceRoot, { recursive: true, encoding: "utf8" })
    .filter((file) => file.endsWith(".vue"))
    .flatMap((file) => {
      const source = readFileSync(join(sourceRoot, file), "utf8");
      // Attribute values may contain ">", so skip over quoted text.
      const pattern = new RegExp(`<${name}\\b(?:"[^"]*"|[^">])*>`, "g");
      return [...source.matchAll(pattern)].map(([tag]) => ({
        file,
        tag,
      }));
    });
}

describe("accessible names", () => {
  it("uses AppSelect, because NSelect has no name or role where it takes focus", () => {
    expect(openingTags("n-select")).toEqual([]);
  });

  it("names every select", () => {
    const selects = openingTags("app-select");
    expect(selects.length).toBeGreaterThan(0);
    expect(selects.filter(({ tag }) => !/\saria-label="/.test(tag))).toEqual([]);
  });

  it("names every preset dialog, because Naive UI does not link the title", () => {
    const dialogs = openingTags("n-modal").filter(({ tag }) =>
      tag.includes('preset="dialog"'),
    );
    expect(dialogs.length).toBeGreaterThan(0);
    expect(dialogs.filter(({ tag }) => !/\s:?aria-label="/.test(tag))).toEqual([]);
  });

  it("puts input names on the input, not on Naive UI's wrapper", () => {
    const inputs = [...openingTags("n-input"), ...openingTags("n-input-number")];
    expect(inputs.length).toBeGreaterThan(0);
    expect(inputs.filter(({ tag }) => /\s:?aria-label="/.test(tag))).toEqual([]);
  });
});

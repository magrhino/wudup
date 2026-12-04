import { describe, expect, it } from "vitest";

import { extractChangelogSection } from "../src/utils/releaseChangelogMarkdown";

describe("release changelog markdown sections", () => {
  it("extracts a Mousehole-style tag section", () => {
    const markdown = [
      "# Changelog",
      "",
      "## Unreleased",
      "",
      "- Future work",
      "",
      "## [v0.5.0](https://github.com/t-mart/mousehole/releases/tag/v0.5.0) - 2026-06-20",
      "",
      "- **Breaking**: Live updates use Server-Sent Events instead of WebSockets.",
      "- **Added**: Docker secrets support.",
      "",
      "## [v0.4.0](https://github.com/t-mart/mousehole/releases/tag/v0.4.0) - 2026-06-04",
      "",
      "- Older release",
    ].join("\n");

    const section = extractChangelogSection(markdown, "v0.5.0");

    expect(section).toContain("## [v0.5.0]");
    expect(section).toContain("Server-Sent Events");
    expect(section).toContain("Docker secrets support");
    expect(section).not.toContain("Older release");
  });

  it("matches tags with or without a leading v", () => {
    expect(extractChangelogSection("## [0.5.0]\n\n- Plain tag", "v0.5.0"))
      .toContain("Plain tag");
    expect(extractChangelogSection("## [v0.5.0]\n\n- Prefixed tag", "0.5.0"))
      .toContain("Prefixed tag");
  });

  it("does not strip v from non-version tags", () => {
    for (const [tag, nearMatch] of [
      ["version-1.0", "ersion-1.0"],
      ["vault-1.0", "ault-1.0"],
      ["latest", "vlatest"],
    ]) {
      const markdown = [
        "# Changelog",
        "",
        `## [${nearMatch}]`,
        "",
        "- Wrong section",
        "",
        `## [${tag}]`,
        "",
        "- Exact section",
      ].join("\n");

      const section = extractChangelogSection(markdown, tag);

      expect(section).toContain(`## [${tag}]`);
      expect(section).toContain("Exact section");
      expect(section).not.toContain("Wrong section");
    }
  });

  it("does not prefix-match longer version headings", () => {
    const markdown = [
      "# Changelog",
      "",
      "## [v1.2.1](https://github.com/t-mart/mousehole/releases/tag/v1.2.1)",
      "",
      "- Patch release",
      "",
      "## [v1.2](https://github.com/t-mart/mousehole/releases/tag/v1.2)",
      "",
      "- Minor release",
    ].join("\n");

    const section = extractChangelogSection(markdown, "v1.2");

    expect(section).toContain("## [v1.2]");
    expect(section).toContain("Minor release");
    expect(section).not.toContain("Patch release");
  });

  it("does not match a tag from a markdown link URL in a heading", () => {
    const markdown = [
      "# Changelog",
      "",
      "## [Release notes](https://github.com/t-mart/mousehole/releases/tag/v1.2)",
      "",
      "- Wrong section",
      "",
      "## [v1.2]",
      "",
      "- Exact release",
    ].join("\n");

    const section = extractChangelogSection(markdown, "v1.2");

    expect(section).toContain("## [v1.2]");
    expect(section).toContain("Exact release");
    expect(section).not.toContain("Wrong section");
  });

  it("prefers the release heading over a subsection that mentions it", () => {
    const markdown = [
      "## v2.0",
      "### Upgrading from v1.2",
      "- Breaking migration",
      "## v1.2",
      "- Bugfix",
    ].join("\n");

    expect(extractChangelogSection(markdown, "v1.2")).toBe("## v1.2\n- Bugfix");
    expect(extractChangelogSection("## Release v1.2\n\n- Named", "v1.2"))
      .toContain("Named");
  });

  it("ignores headings inside fenced code", () => {
    const markdown = [
      "## v1.2",
      "```sh",
      "# Configuration",
      "",
      "export FOO=1",
      "```",
      "~~~",
      "## v1.2 example",
      "~~~",
      "- **Breaking**: later change",
      "## v1.1",
      "- Older",
    ].join("\n");

    const section = extractChangelogSection(markdown, "v1.2");

    expect(section.startsWith("## v1.2\n```sh")).toBe(true);
    expect(section).toContain("later change");
    expect(section).not.toContain("Older");
  });

  it("keeps underscores inside version tags while dropping emphasis", () => {
    expect(extractChangelogSection("## v12\n\n- Wrong\n\n## v1_2\n\n- Right", "v1_2"))
      .toBe("## v1_2\n\n- Right");
    expect(extractChangelogSection("## _v1.2_\n\n- Emphasised", "v1.2"))
      .toContain("Emphasised");
  });

  it("matches hyphen-suffixed version tags and rejects long non-versions", () => {
    expect(extractChangelogSection("## 1.2-3a\n\n- Hyphen suffix", "v1.2-3a"))
      .toContain("Hyphen suffix");
    const longTag = `1${"-1".repeat(5000)}!`;
    expect(extractChangelogSection("## 1.0\n\n- Old", longTag)).toBe("");
  });

  it("does not match version headings with delimiter suffixes", () => {
    for (const suffix of [".1", "-rc.1", "+build", "/alpine", "_hotfix"]) {
      const markdown = [
        "# Changelog",
        "",
        `## [v1.2${suffix}]`,
        "",
        "- Suffixed release",
        "",
        "## [v1.2]",
        "",
        "- Exact release",
      ].join("\n");

      const section = extractChangelogSection(markdown, "v1.2");

      expect(section).toContain("## [v1.2]");
      expect(section).toContain("Exact release");
      expect(section).not.toContain("Suffixed release");
    }
  });
});

import { expect, it } from "vitest";
import { ERASER_IMAGE_DIR, STICK_IMAGE_DIR } from "@/lib/stick-image";
import { imageLinks } from "./links.server";

const manifest = {
  version: "v1",
  file: "nexwipe-eraser-company-v1.img.xz",
  size: 3,
  sha256: "a".repeat(64),
  parts: [{ name: "part-000", size: 3, sha256: "b".repeat(64) }],
};

function setup({ role = true, enabled = true, promoted = true, signed = "https://signed/0" } = {}) {
  const asked: string[] = [];
  const user = {
    rpc: async () => ({ data: role, error: null }),
    from: () => ({
      select: () => ({
        eq: () => ({ maybeSingle: async () => ({ data: { enabled }, error: null }) }),
      }),
    }),
  };
  const bucket = {
    download: async (p: string) => {
      asked.push(p);
      return promoted
        ? { data: { text: async () => JSON.stringify(manifest) }, error: null }
        : { data: null, error: new Error("not found") };
    },
    createSignedUrls: async (paths: string[]) => {
      asked.push(...paths);
      return { data: paths.map(() => ({ signedUrl: signed })), error: null };
    },
  };
  const links = (dir: typeof ERASER_IMAGE_DIR | typeof STICK_IMAGE_DIR) =>
    imageLinks(user as never, async () => bucket as never, "org", dir);
  return { asked, links };
}

it("gives links to the eraser image from its own folder only", async () => {
  const { asked, links } = setup();
  expect((await links(ERASER_IMAGE_DIR))?.urls).toEqual(["https://signed/0"]);
  expect(asked).toEqual(["eraser-image/latest.json", "eraser-image/builds/v1/part-000"]);
});

it("refuses technicians and a company that is not switched on, before touching the storage", async () => {
  for (const off of [{ role: false }, { enabled: false }]) {
    const { asked, links } = setup(off);
    await expect(links(ERASER_IMAGE_DIR)).rejects.toThrow(/owners and admin|switched on/i);
    expect(asked).toEqual([]);
  }
});

it("the read-only stick image does not need the eraser switch", async () => {
  const { asked, links } = setup({ enabled: false });
  expect(await links(STICK_IMAGE_DIR)).not.toBeNull();
  expect(asked[0]).toBe("stick-image/latest.json");
});

it("nothing promoted = no links; a missing piece is an error", async () => {
  expect(await setup({ promoted: false }).links(ERASER_IMAGE_DIR)).toBeNull();
  await expect(setup({ signed: "" }).links(ERASER_IMAGE_DIR)).rejects.toThrow(/incomplete/);
});

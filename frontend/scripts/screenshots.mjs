/**
 * Takes the pictures in docs/screenshots from the running application, with the sample documents.
 *
 *   npm run screenshots        (both servers must be running; a language model is optional)
 *
 * Everything on the pictures is what the application did at that moment. Inquiries made here are deleted at the end.
 */
import { mkdirSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { ADDRESS, answerReady, documentsReady, openChrome, watch } from "./browser.mjs";

const folder = fileURLToPath(new URL("../../docs/screenshots/", import.meta.url));
mkdirSync(folder, { recursive: true });
const browser = await openChrome();
const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
page.setDefaultTimeout(20_000);
const problems = watch(page);
const button = (name, scope = page) => scope.getByRole("button", { name, exact: true });
const desk = (name) => page.locator(".masthead").getByRole("button", { name }).click();
const shot = async (name) => {
  await page.evaluate(() => document.fonts.ready);
  await page.mouse.move(0, 0);
  await page.waitForTimeout(400);
  await page.screenshot({ path: `${folder}${name}.png` });
  console.log(`${name}.png`);
};
const ask = async (question) => {
  await page.locator("#question").fill(question);
  await page.keyboard.press("Enter");
  await page.locator(".working").waitFor();
  await answerReady(page);
};
const inquiries = async () => (await page.request.get(`${ADDRESS}/api/inquiries`)).json();

try {
  await page.goto(ADDRESS);
  await page.getByLabel("Question", { exact: true }).waitFor();
  const before = new Set((await inquiries()).map((item) => item.id));
  const samples = button("Add sample documents");
  if (await samples.count()) {
    await shot("empty-library");
    await samples.click();
  } else await page.locator(".collections").getByRole("button", { name: /Tarnholt/ }).click();
  await page.locator(".documents li").nth(14).waitFor();
  await documentsReady(page);

  await ask("What changed for hotels between the travel policy of 2024 and the one of 2026?");
  await page.locator(".sheet mark").first().waitFor();
  await shot("answer");

  await button("Original").click();
  await page.locator(".facsimile .box").first().waitFor();
  await shot("original-page");
  await button("Text").click();

  await button("← All inquiries").click();
  await ask("Who won the football world cup in 1998?");
  await shot("declined");

  await desk("Find");
  await page.getByLabel("Find passages").fill("What does E-204 mean?");
  await page.keyboard.press("Enter");
  await page.locator(".index li").first().waitFor();
  await page.locator(".index .link").first().click();
  await page.locator(".index summary").first().click();
  await shot("search");

  await desk("Compare");
  await page.getByLabel("First").selectOption({ label: "Travel and Expenses Policy 2024" });
  await page.getByLabel("Second").selectOption({ label: "Travel and Expenses Policy 2026" });
  await button("Compare", page.locator(".question")).click();
  await page.locator(".change.changed .citation").first().waitFor({ timeout: 60_000 });
  await page.locator(".change.changed", { hasText: "Business class" }).locator(".citation").last().click();
  await shot("compare");

  await page.locator(".documents").getByRole("button", { name: /^Board Report/ }).click();
  const summarise = button("Summarise");
  if (await summarise.count()) await summarise.click();
  await button("Summarise again").waitFor({ timeout: 180_000 });
  await page.locator(".record .citation").first().click();
  await shot("summary");

  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(ADDRESS);
  await page.locator(".history .link").nth(1).click();
  await page.locator(".entry").first().waitFor();
  await shot("phone-answer");
  await page.locator(".reference").first().click();
  await page.locator(".sheet mark").first().waitFor();
  await shot("phone-page");

  for (const item of await inquiries())
    if (!before.has(item.id)) await page.request.delete(`${ADDRESS}/api/inquiries/${item.id}`);
  if (problems.length > 0) throw new Error(problems.join("\n"));
} finally {
  await browser.close();
}

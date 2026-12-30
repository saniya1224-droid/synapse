/** What the two browser scripts share. They drive the installed Chrome; nothing is downloaded. */
import { existsSync } from "node:fs";
import { chromium } from "playwright-core";

export const ADDRESS = process.env.SYNAPSE_WEB ?? "http://localhost:5104";

export async function openChrome() {
  const executablePath = process.env.CHROME_PATH;
  if (executablePath && !existsSync(executablePath)) throw new Error(`CHROME_PATH does not exist: ${executablePath}`);
  return chromium.launch(executablePath ? { executablePath } : { channel: "chrome" });
}

/** Collects everything that should not happen in normal use. A refused upload is expected to answer with 4xx. */
export function watch(page) {
  const problems = [];
  page.on("pageerror", (error) => problems.push(`Uncaught: ${error.message}`));
  page.on("console", (message) => {
    const refusedUpload = message.location().url.endsWith("/api/documents") && message.text().includes("status of 4");
    if (["error", "warning"].includes(message.type()) && !refusedUpload) problems.push(`Console: ${message.text()}`);
  });
  page.on("response", (response) => {
    if (response.status() >= 500) problems.push(`${response.status()}: ${response.url()}`);
  });
  return problems;
}

export async function documentsReady(page) {
  await page.waitForFunction(() => !document.querySelector(".library")?.textContent.includes("Preparing"), null, {
    timeout: 120_000,
  });
}

export async function answerReady(page) {
  await page.waitForFunction(() => !document.querySelector(".working"), null, { timeout: 180_000 });
}

const { chromium } = require("playwright"),
  assert = require("node:assert/strict");
(async () => {
  const browser = await chromium.launch({
    executablePath: process.env.CHROMIUM_PATH,
  });
  try {
    const p = await browser.newPage();
    p.setDefaultTimeout(10000);
    const errors = [];
    p.on("pageerror", (e) => errors.push(e.message));
    let list = [],
      body,
      failed = false;
    await p.route("http://studio.test/**", async (r) => {
      const q = r.request(),
        url = new URL(q.url());
      if (url.pathname === "/")
        return r.fulfill({
          path: "app/templates/index.html",
          contentType: "text/html",
        });
      if (url.pathname === "/projects") {
        if (q.method() === "POST") {
          if (failed) return r.fulfill({ status: 503, body: "" });
          body = q.postDataJSON();
          list = [
            {
              ...body,
              project_id: 1,
              status: "pending",
              created_at: "2026-01-01",
            },
          ];
          return r.fulfill({ status: 201, json: list[0] });
        }
        return r.fulfill({ json: list });
      }
      if (url.pathname === "/progress/1") {
        list[0] = {
          ...list[0],
          status: "done",
          plan: {
            scenes: [
              {
                video_description: "<test>",
                duration_sec: 3,
                renderer: "opencv",
              },
            ],
          },
          results: { final_mp4: "output.mp4" },
          render_jobs: [
            {
              job_id: 9,
              status: "done",
              renderer: "opencv",
              output_path: "a.mp4",
            },
          ],
        };
        return r.fulfill({
          contentType: "text/event-stream",
          body: "event: status\ndata: " + JSON.stringify(list[0]) + "\n\n",
        });
      }
      return r.fulfill({ status: 404, body: "" });
    });
    await p.goto("http://studio.test/");
    await p.getByText("No projects yet").waitFor();
    for (const width of [1440, 768, 390, 320]) {
      await p.setViewportSize({ width, height: 960 });
      assert.ok(
        await p.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth,
        ),
      );
    }
    await p.setViewportSize({ width: 1330, height: 920 });
    await p.click("#theme");
    await p.click(".idea");
    await p.click("#engine");
    await p.click("#choices label:nth-child(2)");
    await p.focus("#prompt");
    await p.keyboard.press("Control+Enter");
    await p.locator(".done").waitFor();
    assert.deepEqual(body.renderers, ["opencv"]);
    assert.ok(body.prompt.includes("solar eclipse"));
    await p.click("nav a:last-child");
    await p.fill("input[type=search]", "abcxyz");
    await p.getByText("No matching projects").waitFor();
    await p.fill("input[type=search]", "eclipse");
    await p.selectOption("select", "done");
    await p.click("details.plan summary");
    assert.ok(await p.getByText("<test>").isVisible());
    assert.equal(await p.locator("video").count(), 2);
    await p.click("[data-reuse]");
    await p.reload();
    assert.equal(await p.inputValue("#prompt"), body.prompt);
    assert.equal(await p.getAttribute("html", "data-theme"), "dark");
    failed = true;
    await p.click("#generate");
    await p.getByText(/Could not queue/).waitFor();
    assert.deepEqual(errors, []);
    console.log("Studio UI tests passed");
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});

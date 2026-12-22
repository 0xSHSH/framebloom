"use strict";

const express = require("express");
const { v4: uuidv4 } = require("uuid");
const winston = require("winston");
const fs = require("fs").promises;
const path = require("path");
const { exec } = require("child_process");
const util = require("util");

const execPromise = util.promisify(exec);

// ---------------------------------------------------------------------------
// Logger
// ---------------------------------------------------------------------------
const logger = winston.createLogger({
  level: process.env.LOG_LEVEL || "info",
  format: winston.format.combine(
    winston.format.timestamp(),
    winston.format.json()
  ),
  transports: [new winston.transports.Console()],
});

// ---------------------------------------------------------------------------
// App
// ---------------------------------------------------------------------------
const app = express();
app.use(express.json({ limit: "50mb" }));

const PORT = parseInt(process.env.PORT || "3000", 10);
const HOST = process.env.HOST || "0.0.0.0";

const SUPPORTED_RENDERERS = new Set(["remotion", "rendervid", "motion-canvas"]);

// ---------------------------------------------------------------------------
// Routes
// ---------------------------------------------------------------------------

app.get("/health", (_req, res) => {
  res.json({ status: "healthy", service: "node-renderer", version: "0.2.0" });
});

app.post("/render", async (req, res) => {
  req.setTimeout(180000); // 3 mins timeout
  res.setTimeout(180000);

  const { renderer, prompt, job_id: clientJobId, code, output_path } = req.body;

  if (!renderer) return res.status(400).json({ error: "Missing required field: renderer" });
  if (!SUPPORTED_RENDERERS.has(renderer)) {
    return res.status(400).json({ error: `Unsupported renderer '${renderer}'.` });
  }
  if (!code) return res.status(400).json({ error: "Missing required field: code" });
  if (!output_path) return res.status(400).json({ error: "Missing required field: output_path" });

  const jobId = clientJobId || uuidv4();
  logger.info("Render job received", { jobId, renderer, promptLength: prompt?.length });

  try {
    const jobDir = path.dirname(output_path);
    await fs.mkdir(jobDir, { recursive: true });

    if (renderer === "remotion") {
      const codePath = path.join(jobDir, `remotion_root_${jobId}.jsx`);
      await fs.writeFile(codePath, code, "utf8");

      logger.info(`Rendering remotion job ${jobId}`, { codePath, output_path });

      // Run from the project root (where package.json and node_modules are located)
      const cwd = path.resolve(__dirname, "..");
      const cmd = `npx remotion render ${codePath} FramebloomVideo ${output_path} --log=info`;
      
      const { stdout, stderr } = await execPromise(cmd, { cwd, timeout: 180000 });
      logger.info("Remotion finished", { jobId });
      
      return res.json({
        job_id: jobId,
        renderer,
        status: "done",
        output_path: output_path,
        logs: stdout + "\n" + stderr,
        error: null
      });
    } else {
      return res.status(400).json({ error: `Renderer ${renderer} not implemented yet` });
    }
  } catch (err) {
    logger.error("Render job failed", { jobId, error: err.message, stderr: err.stderr });
    return res.status(500).json({
      job_id: jobId,
      renderer,
      status: "error",
      output_path: null,
      logs: (err.stdout || "") + "\n" + (err.stderr || ""),
      error: err.message + "\n" + (err.stderr || "")
    });
  }
});

app.use((_req, res) => {
  res.status(404).json({ error: "Not found" });
});

app.listen(PORT, HOST, () => {
  logger.info(`Node renderer listening on http://${HOST}:${PORT}`);
});

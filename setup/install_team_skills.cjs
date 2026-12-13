#!/usr/bin/env node
const { spawnSync } = require("node:child_process");
const { join } = require("node:path");

const { status, error } = spawnSync(
  "bash",
  [join(__dirname, "install_team_skills.sh"), "--remote"],
  { stdio: "inherit" },
);

if (error) console.error(`Não foi possível iniciar o instalador: ${error.message}`);
process.exitCode = status ?? 1;

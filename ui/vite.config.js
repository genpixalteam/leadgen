import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { spawn } from "node:child_process";
import net from "node:net";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const rootDir = path.resolve(__dirname, "..");

function isPortOpen(port, host = "127.0.0.1") {
  return new Promise((resolve) => {
    const sock = net.createConnection({ port, host });
    sock.once("connect", () => {
      sock.destroy();
      resolve(true);
    });
    sock.once("error", () => resolve(false));
  });
}

function leadgenApiPlugin() {
  let apiProc = null;
  return {
    name: "leadgen-api-autostart",
    async configureServer(server) {
      if (process.env.LEADGEN_MANAGED_API === "1") return;
      const alreadyUp = await isPortOpen(8787);
      if (!alreadyUp) {
        const pyExe = path.join(rootDir, ".venv", "Scripts", "python.exe");
        const serverPy = path.join(rootDir, "server.py");
        apiProc = spawn(pyExe, [serverPy], {
          cwd: rootDir,
          stdio: "inherit",
        });
        // Wait briefly for port 8787 to bind before Vite serves requests
        for (let i = 0; i < 20; i++) {
          if (await isPortOpen(8787)) break;
          await new Promise((r) => setTimeout(r, 150));
        }
      }
      server.httpServer?.once("close", () => {
        if (apiProc && !apiProc.killed) {
          apiProc.kill();
        }
      });
    },
  };
}

export default defineConfig({
  plugins: [react(), leadgenApiPlugin()],
  server: {
    host: true,
    port: 5173,
    proxy: {
      "/api": {
        target: "http://127.0.0.1:8787",
        changeOrigin: true,
        timeout: 600000,
        proxyTimeout: 600000,
      },
    },
  },
  preview: {
    host: true,
    port: 5173,
    proxy: {
      "/api": {
        target: "http://127.0.0.1:8787",
        changeOrigin: true,
        timeout: 600000,
        proxyTimeout: 600000,
      },
    },
  },
});

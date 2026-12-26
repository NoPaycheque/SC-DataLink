// The AI helper's model runs here, off the dashboard's main thread (WebLLM, app/static/vendor/web-llm.js unmodified).
import { WebWorkerMLCEngineHandler } from "./vendor/web-llm.js";

const handler = new WebWorkerMLCEngineHandler();
self.onmessage = (msg) => handler.onmessage(msg);

import { createOpenAI } from "@ai-sdk/openai";
import {
  customProvider,
  extractReasoningMiddleware,
  wrapLanguageModel,
} from "ai";
import { isTestEnvironment } from "../constants";

// The LLM is reached through the OpenAI API, which OpenAI and most gateways and providers offer
// (RWTH KI:connect, Ollama, vLLM, ...). LLM_BASE_URL selects the endpoint (default: OpenAI), and
// LLM_MODEL is the model name that endpoint lists.
const openai = createOpenAI({
  apiKey: process.env.LLM_API_KEY,
  baseURL: process.env.LLM_BASE_URL || undefined,
});
const llmModel = process.env.LLM_MODEL ?? "gpt-4.1-mini";

export const myProvider = isTestEnvironment
  ? (() => {
      const {
        artifactModel,
        chatModel,
        reasoningModel,
        titleModel,
      } = require("./models.mock");
      return customProvider({
        languageModels: {
          "chat-model": chatModel,
          "chat-model-reasoning": reasoningModel,
          "title-model": titleModel,
          "artifact-model": artifactModel,
        },
      });
    })()
  : customProvider({
      languageModels: {
        "chat-model": openai(llmModel),
        "chat-model-reasoning": wrapLanguageModel({
          model: openai(llmModel),
          middleware: extractReasoningMiddleware({ tagName: "think" }),
        }),
        "title-model": openai(llmModel),
        "artifact-model": openai(llmModel),
      },
    });

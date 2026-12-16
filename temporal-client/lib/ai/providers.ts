import { openai } from "@ai-sdk/openai";
import {
  customProvider,
  extractReasoningMiddleware,
  wrapLanguageModel,
} from "ai";
import { isTestEnvironment } from "../constants";

// The LLM model. With an OpenAI-compatible gateway (e.g. RWTH KI:connect, set OPENAI_BASE_URL),
// this is the name the gateway lists for the model.
const llmModel = process.env.DIAOS_LLM_MODEL ?? "gpt-4.1-mini";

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

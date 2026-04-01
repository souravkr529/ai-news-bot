import os
from typing import List, Dict, Any, Optional
import google.generativeai as genai
from .base_provider import BaseLLMProvider
from ..logger import setup_logger

logger = setup_logger(__name__)

class GeminiProvider(BaseLLMProvider):

    def __init__(self, api_key: Optional[str] = None, model: Optional[str] = None):
        api_key = api_key or os.getenv("GOOGLE_API_KEY")
        if not api_key:
            raise ValueError(
                "Google API key must be provided or set in GOOGLE_API_KEY environment variable"
            )

        super().__init__(api_key=api_key, model=model or self.default_model)

        genai.configure(api_key=self.api_key)
        self.client = genai.GenerativeModel(self.model)
        logger.info(f"Gemini provider initialized with model: {self.model}")

    @property
    def provider_name(self) -> str:
        return "gemini"

    @property
    def default_model(self) -> str:
        return "gemini-3-pro-preview"

    def generate(
        self,
        messages: List[Dict[str, str]],
        max_tokens: int = 2000,
        temperature: float = 1.0,
        **kwargs
    ) -> str:
        try:
            logger.debug(f"Calling Gemini API with {len(messages)} messages")

            gemini_messages = self._convert_messages_to_gemini_format(messages)

            generation_config = genai.types.GenerationConfig(
                max_output_tokens=max_tokens,
                temperature=temperature,
            )

            response = self.client.generate_content(
                gemini_messages,
                generation_config=generation_config,
            )

            if response.text:
                return response.text

            raise Exception("No response received from Gemini")

        except Exception as e:
            logger.error(f"Gemini API error: {str(e)}", exc_info=True)
            raise

    def generate_with_tools(
        self,
        messages: List[Dict[str, Any]],
        tools: List[Dict[str, Any]],
        max_tokens: int = 2000,
        max_iterations: int = 8,
        tool_handler: Optional[callable] = None,
        **kwargs
    ) -> str:
        try:
            logger.debug(f"Calling Gemini API with tools, max_iterations={max_iterations}")

            gemini_tools = self._convert_tools_to_gemini_format(tools)

            return self.generate(messages, max_tokens=max_tokens, **kwargs)

        except Exception as e:
            logger.error(f"Gemini API error with tools: {str(e)}", exc_info=True)
            raise

    def _convert_messages_to_gemini_format(self, messages: List[Dict[str, str]]) -> str:
        prompt_parts = []

        for msg in messages:
            role = msg.get("role", "user")
            content = msg.get("content", "")

            if role == "system":
                prompt_parts.append(f"System: {content}")
            elif role == "user":
                prompt_parts.append(f"User: {content}")
            elif role == "assistant":
                prompt_parts.append(f"Assistant: {content}")

        return "\n\n".join(prompt_parts)

    def _convert_tools_to_gemini_format(self, tools: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        return tools

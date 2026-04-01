import os
from typing import List, Dict, Any, Optional
from openai import OpenAI
from .base_provider import BaseLLMProvider
from ..logger import setup_logger

logger = setup_logger(__name__)

class OpenAIProvider(BaseLLMProvider):

    def __init__(self, api_key: Optional[str] = None, model: Optional[str] = None):
        api_key = api_key or os.getenv("OPENAI_API_KEY")
        if not api_key:
            raise ValueError(
                "OpenAI API key must be provided or set in OPENAI_API_KEY environment variable"
            )

        super().__init__(api_key=api_key, model=model or self.default_model)

        self.client = OpenAI(api_key=self.api_key)
        logger.info(f"OpenAI provider initialized with model: {self.model}")

    @property
    def provider_name(self) -> str:
        return "openai"

    @property
    def default_model(self) -> str:
        return "gpt-5.1"

    def _normalize_tools(self, tools: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        normalized_tools: List[Dict[str, Any]] = []
        for tool in tools:
            if tool.get("type") == "function":
                normalized_tools.append(tool)
                continue

            if "name" in tool and "input_schema" in tool:
                normalized_tools.append(
                    {
                        "type": "function",
                        "function": {
                            "name": tool["name"],
                            "description": tool.get("description", ""),
                            "parameters": tool.get("input_schema", {"type": "object", "properties": {}}),
                        },
                    }
                )
                continue

            normalized_tools.append(tool)
        return normalized_tools

    def generate(
        self,
        messages: List[Dict[str, str]],
        max_tokens: int = 2000,
        temperature: float = 1.0,
        **kwargs
    ) -> str:
        try:
            logger.debug(f"Calling OpenAI API with {len(messages)} messages")

            response = self.client.chat.completions.create(
                model=self.model,
                messages=messages,
                max_tokens=max_tokens,
                temperature=temperature,
                **kwargs
            )

            if response.choices and len(response.choices) > 0:
                return response.choices[0].message.content

            raise Exception("No response received from OpenAI")

        except Exception as e:
            logger.error(f"OpenAI API error: {str(e)}", exc_info=True)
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
            logger.debug(f"Calling OpenAI API with tools, max_iterations={max_iterations}")

            response_text = None
            normalized_tools = self._normalize_tools(tools)

            for iteration in range(max_iterations):

                response = self.client.chat.completions.create(
                    model=self.model,
                    messages=messages,
                    tools=normalized_tools,
                    max_tokens=max_tokens,
                    **kwargs
                )

                message = response.choices[0].message
                finish_reason = response.choices[0].finish_reason

                logger.debug(f"Iteration {iteration + 1}: finish_reason = {finish_reason}")

                if finish_reason == "stop" or not message.tool_calls:
                    response_text = message.content
                    break

                elif finish_reason == "tool_calls" or message.tool_calls:

                    messages.append({
                        "role": "assistant",
                        "content": message.content,
                        "tool_calls": [
                            {
                                "id": tc.id,
                                "type": "function",
                                "function": {
                                    "name": tc.function.name,
                                    "arguments": tc.function.arguments
                                }
                            }
                            for tc in message.tool_calls
                        ]
                    })

                    for tool_call in message.tool_calls:
                        tool_name = tool_call.function.name

                        import json
                        tool_input = json.loads(tool_call.function.arguments)

                        logger.info(f"Tool call: {tool_name} with input: {tool_input}")

                        if tool_handler:
                            result_text = tool_handler(tool_name, tool_input, tool_call.id)

                            messages.append({
                                "role": "tool",
                                "tool_call_id": tool_call.id,
                                "name": tool_name,
                                "content": result_text
                            })
                else:

                    break

            if response_text is None:
                raise Exception("No text response received from OpenAI")

            logger.info("OpenAI generation with tools completed successfully")
            return response_text

        except Exception as e:
            logger.error(f"OpenAI API error with tools: {str(e)}", exc_info=True)
            raise

import os
from typing import List, Dict, Any, Optional
from anthropic import Anthropic
from .base_provider import BaseLLMProvider
from ..logger import setup_logger

logger = setup_logger(__name__)

class ClaudeProvider(BaseLLMProvider):

    def __init__(self, api_key: Optional[str] = None, model: Optional[str] = None):
        api_key = api_key or os.getenv("ANTHROPIC_API_KEY")
        if not api_key:
            raise ValueError(
                "Anthropic API key must be provided or set in ANTHROPIC_API_KEY environment variable"
            )

        super().__init__(api_key=api_key, model=model or self.default_model)
        self.client = Anthropic(api_key=self.api_key)
        logger.info(f"Claude provider initialized with model: {self.model}")

    @property
    def provider_name(self) -> str:
        return "claude"

    @property
    def default_model(self) -> str:
        return "claude-sonnet-4-5-20250929"

    def generate(
        self,
        messages: List[Dict[str, str]],
        max_tokens: int = 2000,
        temperature: float = 1.0,
        **kwargs
    ) -> str:
        try:
            logger.debug(f"Calling Claude API with {len(messages)} messages")

            response = self.client.messages.create(
                model=self.model,
                max_tokens=max_tokens,
                temperature=temperature,
                messages=messages,
                **kwargs
            )

            for block in response.content:
                if block.type == "text":
                    return block.text

            raise Exception("No text response received from Claude")

        except Exception as e:
            logger.error(f"Claude API error: {str(e)}", exc_info=True)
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
            logger.debug(f"Calling Claude API with tools, max_iterations={max_iterations}")

            response_text = None

            for iteration in range(max_iterations):

                message = self.client.messages.create(
                    model=self.model,
                    max_tokens=max_tokens,
                    messages=messages,
                    tools=tools,
                    **kwargs
                )

                logger.debug(f"Iteration {iteration + 1}: stop_reason = {message.stop_reason}")

                if message.stop_reason == "end_turn":
                    for block in message.content:
                        if block.type == "text":
                            response_text = block.text
                            break
                    break

                elif message.stop_reason == "tool_use":

                    messages.append({
                        "role": "assistant",
                        "content": message.content
                    })

                    tool_results = []
                    for block in message.content:
                        if block.type == "tool_use":
                            tool_name = block.name
                            tool_input = block.input

                            logger.info(f"Tool call: {tool_name} with input: {tool_input}")

                            if tool_handler:
                                result_text = tool_handler(tool_name, tool_input, block.id)
                                tool_results.append({
                                    "type": "tool_result",
                                    "tool_use_id": block.id,
                                    "content": result_text
                                })

                    if tool_results:
                        messages.append({
                            "role": "user",
                            "content": tool_results
                        })
                    else:
                        break
                else:

                    break

            if response_text is None:
                for block in message.content:
                    if block.type == "text":
                        response_text = block.text
                        break

            if response_text is None:
                raise Exception("No text response received from Claude")

            logger.info("Claude generation with tools completed successfully")
            return response_text

        except Exception as e:
            logger.error(f"Claude API error with tools: {str(e)}", exc_info=True)
            raise

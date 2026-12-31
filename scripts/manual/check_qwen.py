from langchain_ollama import ChatOllama

llm = ChatOllama(
    model="qwen3.5:4b",
    temperature=0,
    num_ctx=4096,
    num_predict=2500,
    reasoning=True
)

response = llm.invoke(
    "Explain packet sniffing in five simple sentences."
)

print("\nFINAL ANSWER:")
print(repr(response.content))

print("\nADDITIONAL DATA:")
print(response.additional_kwargs)

print("\nMETADATA:")
print(response.response_metadata)
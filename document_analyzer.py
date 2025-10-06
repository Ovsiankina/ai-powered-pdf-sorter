import json
import re
import sys
from datetime import datetime

import ollama
from colorama import Fore, Style

BASE_CATEGORY_DESCRIPTIONS = {
    "facture": "A bill or invoice for goods or services",
    "devis": "A quote or estimate for goods or services",
    "mail": "An email or written correspondence",
    "arrêt maladie": "A medical certificate or sick leave document",
    "impots": "Tax-related documents or forms",
    "relevé de comptes": "Bank statement or account summary",
    "autres": "Miscellaneous documents not matching other categories",
}
CATEGORY_FALLBACK_DESCRIPTION = "Existing category discovered in output directory"

category_descriptions = dict(BASE_CATEGORY_DESCRIPTIONS)

# ollamaModel = "qwen2.5:32b"
ollamaModel = "qwen2.5:14b"


def set_known_categories(categories):
    """Seed the category list with directories already present on disk."""
    global category_descriptions
    for category in categories:
        normalized = (category or "").strip()
        if not normalized:
            continue
        if normalized not in category_descriptions:
            category_descriptions[normalized] = CATEGORY_FALLBACK_DESCRIPTION


def register_category(category_name):
    """Track new categories introduced during processing."""
    global category_descriptions
    normalized = (category_name or "").strip()
    if not normalized:
        return
    if normalized.lower() == "uncategorized":
        return
    if normalized not in category_descriptions:
        category_descriptions[normalized] = (
            "Model-introduced category; verify it matches existing taxonomy"
        )


def _category_prompt_block():
    if not category_descriptions:
        return "No existing categories yet."
    lines = [
        f"- {name}: {description}"
        for name, description in sorted(category_descriptions.items())
    ]
    return "\n".join(lines)


def _latest_sentence(text):
    matches = re.findall(r"[^.!?]*[.!?]", text)
    if matches:
        return matches[-1].strip()
    return text.strip()[-120:]


def _display_live_status(text):
    snippet = _latest_sentence(text)
    snippet = snippet.replace("\n", " ").replace("\r", " ")
    line = f"LLM ▶ {snippet[-120:]}"
    sys.stdout.write("\r\033[K" + line)
    sys.stdout.flush()


def _clear_live_status():
    sys.stdout.write("\r\033[K")
    sys.stdout.flush()


def _stream_chat(model, messages, tools=None):
    stream = ollama.chat(model=model, messages=messages, tools=tools, stream=True)
    content_buffer = ""
    tool_calls = None
    role = "assistant"
    try:
        for chunk in stream:
            message = chunk.get("message", {})
            if message.get("role"):
                role = message["role"]
            if "tool_calls" in message:
                tool_calls = message["tool_calls"]
            piece = message.get("content", "")
            if piece:
                content_buffer += piece
                _display_live_status(content_buffer)
            if chunk.get("done"):
                break
    finally:
        _clear_live_status()

    message_payload = {"role": role, "content": content_buffer}
    if tool_calls:
        message_payload["tool_calls"] = tool_calls

    return {"message": message_payload}


def _parse_json_payload(raw_payload, task_label):
    candidate = raw_payload.strip()
    if not candidate:
        raise ValueError(f"Model returned empty payload for {task_label}.")

    try:
        return json.loads(candidate)
    except json.JSONDecodeError:
        match = re.search(r"\{[\s\S]*\}", candidate)
        if match:
            try:
                return json.loads(match.group(0))
            except json.JSONDecodeError as exc:
                raise ValueError(
                    f"Failed to decode JSON payload for {task_label}: {candidate}"
                ) from exc
        raise ValueError(
            f"Model returned non-JSON content for {task_label}: {candidate}"
        )


def _extract_response_payload(response, task_label):
    message = response.get("message", {}) if isinstance(response, dict) else {}
    tool_calls = message.get("tool_calls") or []

    if tool_calls:
        arguments = tool_calls[0]["function"].get("arguments", {})
        if isinstance(arguments, str):
            try:
                return json.loads(arguments)
            except json.JSONDecodeError as exc:
                raise ValueError(
                    f"Unable to decode tool arguments for {task_label}: {arguments}"
                ) from exc
        return arguments

    content = message.get("content", "")
    if content:
        return _parse_json_payload(content, task_label)

    raise ValueError(
        f"Model response missing tool call or JSON payload for {task_label}."
    )


def _invoke_with_tools(messages, tools, task_label, fallback_hint):
    """Call Ollama chat API and normalize tool or JSON responses."""
    try:
        response = _stream_chat(
            model=ollamaModel,
            messages=messages,
            tools=tools,
        )
        return _extract_response_payload(response, task_label)
    except ValueError:
        fallback_messages = [dict(message) for message in messages]
        if fallback_messages:
            fallback_messages[-1]["content"] = (
                f"{fallback_messages[-1]['content']}\n\n"
                f"Return only JSON matching {fallback_hint}."
            )

        fallback_response = _stream_chat(
            model=ollamaModel,
            messages=fallback_messages,
            tools=None,
        )
        return _parse_json_payload(
            fallback_response.get("message", {}).get("content", ""),
            task_label,
        )


def retry_extraction(extraction_func, content, max_retries=3):
    """
    Generic retry function for extractions.

    :param extraction_func: The extraction function to retry.
    :param content: The document content to extract from.
    :param max_retries: Maximum number of retry attempts (default is 3).
    :return: Extracted information or None if all attempts fail.
    """
    for attempt in range(max_retries):
        try:
            result = extraction_func(content)
            return result
        except Exception as e:
            print(
                f"{Fore.YELLOW}Error in {extraction_func.__name__} (Attempt {
                    attempt + 1}/{max_retries}): {str(e)}{Style.RESET_ALL}"
            )
            if attempt < max_retries - 1:
                print(f"{Fore.YELLOW}Retrying ...{Style.RESET_ALL}")

    print(
        f"{Fore.RED}All retry attempts failed for {
            extraction_func.__name__}.{Style.RESET_ALL}"
    )
    return None


def extract_subject(content):
    """Extracts the subject from the document content."""
    response = _invoke_with_tools(
        messages=[
            {
                "role": "system",
                "content": "You are an expert document analyzer specializing in date extraction. Your task is to accurately identify and extract the subject of the document from the given content.",
            },
            {
                "role": "user",
                "content": f"""Analyze the following document content and extract the date of document production.

Instructions:
1. Carefully read through the entire document.
2. Look for any titles or subjects of the document. Focus on what summerizes clearly the nature of the document.
3. If there's no clear titles or subjects, make one yourself that summerizes quickly in short terms what is the nature of this document.

Examples:
Input: "CERTIFICAT MÉDICAL"
Output: {{"subject": "CERTIFICAT MÉDICAL",
    "reasoning": "The subject of the document is clearly stating that this is a medical certificate."}}

Input (Without a clear title): "Facture n 2329 - Loyer mensuel fèvr - Studio "
Output: {{"subject": "Loyer Mensuel Studio",
    "reasoning": "The document doesn't have a clear title but it's clearly a bill for february's rent."}}

Now, analyze this document content:

{content}

Provide your extraction using the push_extracted_date function.""",
            },
        ],
        tools=[
            {
                "type": "function",
                "function": {
                    "name": "push_extracted_date",
                    "description": "Push extracted date and reasoning",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "subject": {
                                "type": "string",
                                "description": "The title or subject of the document.",
                            },
                            "reasoning": {
                                "type": "string",
                                "description": "Explanation for the chosen title or subject and where it has been found in the document or not.",
                            },
                        },
                        "required": ["subject", "reasoning"],
                    },
                },
            }
        ],
        task_label="extract_subject",
        fallback_hint={"subject": "string", "reasoning": "string"},
    )

    return response


def extract_date(content):
    """Extracts the date from the document content."""
    response = _invoke_with_tools(
        messages=[
            {
                "role": "system",
                "content": "You are an expert document analyzer specializing in date extraction. Your task is to accurately identify and extract the date of document production from the given content.",
            },
            {
                "role": "user",
                "content": f"""Analyze the following document content and extract the date of document production.

Instructions:
1. Carefully read through the entire document.
2. Look for any mentions of dates, focusing on those that seem to indicate when the document was created or issued.
3. If multiple dates are present, use context to determine which is most likely the document production date.
4. If no explicit date is found, use any contextual clues to make your best estimate.
5. Format the date as YYYY-MM-DD.
6. If the day is uncertain, use the first day of the month (01).
7. If the month is uncertain, use January (01).
8. Provide your reasoning for the chosen date.

Examples:
Input: "Invoice dated 15/04/2023 for services rendered in March 2023"
Output: {{"date": "2023-04-15",
    "reasoning": "Explicit invoice date provided in DD/MM/YYYY format."}}

Input: "Quarterly report - Q2 2023"
Output: {{"date": "2023-04-01",
    "reasoning": "Document is for Q2 2023. Used the first day of the quarter as the best estimate."}}

Now, analyze this document content:

{content}

Provide your extraction using the push_extracted_date function.""",
            },
        ],
        tools=[
            {
                "type": "function",
                "function": {
                    "name": "push_extracted_date",
                    "description": "Push extracted date and reasoning",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "date": {
                                "type": "string",
                                "description": "The date of the document in YYYY-MM-DD format.",
                            },
                            "reasoning": {
                                "type": "string",
                                "description": "Explanation for the chosen date.",
                            },
                        },
                        "required": ["date", "reasoning"],
                    },
                },
            }
        ],
        task_label="extract_date",
        fallback_hint={"date": "YYYY-MM-DD", "reasoning": "string"},
    )

    return response


def extract_type(content):
    """Extracts the document type from the content."""
    type_descriptions = _category_prompt_block()

    response = _invoke_with_tools(
        messages=[
            {
                "role": "system",
                "content": "You are an expert document classifier with deep knowledge of various document types and their characteristics.",
            },
            {
                "role": "user",
                "content": f"""Analyze the following document content and determine its type based on the known categories.

Known Categories:
{type_descriptions}

Instructions:
1. Carefully read through the entire document content.
2. Consider the structure, language, and purpose of the document.
3. Prefer reusing one of the known categories when it is a good fit.
4. If no category fits, propose a concise new category name (avoid duplicates and overly generic labels).
5. Explain the reasoning behind your choice, including why you selected or introduced the category.

Thought Process:
1. What is the main purpose of this document?
2. What key features or sections does it contain?
3. How does its structure compare to typical examples of each document type?
4. Are there any specific keywords or phrases that strongly indicate a particular type?

Examples:
Input: "Dear Mr. Smith, Thank you for your interest in our services. Please find attached our quote for the project discussed..."
Output: {{"type": "devis", "reasoning": "The document is clearly offering a quote for services, which matches the description of 'devis'."}}

Input: "MEDICAL CERTIFICATE - This is to certify that John Doe is unfit for work from 10/05/2023 to 17/05/2023 due to illness."
Output: {{"type": "arrêt maladie", "reasoning": "This is a medical certificate stating unfitness for work, which directly corresponds to the 'arrêt maladie' category."}}

Now, analyze this document content:

{content}

Provide your classification using the push_extracted_type function.""",
            },
        ],
        tools=[
            {
                "type": "function",
                "function": {
                    "name": "push_extracted_type",
                    "description": "Push extracted document type and reasoning",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "type": {
                                "type": "string",
                                "description": "The type of document.",
                            },
                            "reasoning": {
                                "type": "string",
                                "description": "Explanation for the chosen document type.",
                            },
                        },
                        "required": ["type", "reasoning"],
                    },
                },
            }
        ],
        task_label="extract_type",
        fallback_hint={"type": "string", "reasoning": "string"},
    )

    extracted_info = response
    doc_type = extracted_info.get("type")
    type_description = category_descriptions.get(
        doc_type, "New category (pending validation)"
    )

    print(
        f"{Fore.CYAN}Extracted type:{Style.RESET_ALL} {doc_type} ({type_description})"
    )
    print(
        f"{Fore.CYAN}Reasoning:{Style.RESET_ALL} {
            extracted_info['reasoning']}"
    )
    return extracted_info


def extract_emitter(content):
    """Extracts the emitter from the document content."""
    response = _invoke_with_tools(
        messages=[
            {
                "role": "system",
                "content": "You are an expert in document analysis, specializing in identifying the sources or creators of documents.",
            },
            {
                "role": "user",
                "content": f"""Analyze the following document content and extract the name of the person or organization who sent or created this document.

Instructions:
1. Carefully examine the document for sender information, typically found at the top or bottom of the document.
2. Look for company letterheads, logos, or official stamps that might indicate the sender.
3. Check for signatures or contact information that could reveal the emitter.
4. If the emitter is not explicitly stated, use contextual clues to make your best guess.
5. Provide a confidence level (High, Medium, Low) for your extraction.

Examples:
Input: "From: Acme Corporation\nTo: John Doe\nSubject: Invoice for Services"
Output: {{"emitter": "Acme Corporation", "confidence": "High",
    "reasoning": "Clearly stated as the sender at the beginning of the document."}}

Input: "Thank you for your purchase. If you have any questions, please contact support@techstore.com"
Output: {{"emitter": "TechStore", "confidence": "Medium",
    "reasoning": "Inferred from the support email domain, but company name not explicitly stated."}}

Now, analyze this document content:

{content}

Provide your extraction using the push_extracted_emitter function.""",
            },
        ],
        tools=[
            {
                "type": "function",
                "function": {
                    "name": "push_extracted_emitter",
                    "description": "Push extracted emitter, confidence, and reasoning",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "emitter": {
                                "type": "string",
                                "description": "The name of the person or organization who sent or created the document.",
                            },
                            "confidence": {
                                "type": "string",
                                "enum": ["High", "Medium", "Low"],
                                "description": "Confidence level of the extraction.",
                            },
                            "reasoning": {
                                "type": "string",
                                "description": "Explanation for the chosen emitter and confidence level.",
                            },
                        },
                        "required": ["emitter", "confidence", "reasoning"],
                    },
                },
            }
        ],
        task_label="extract_emitter",
        fallback_hint={
            "emitter": "string",
            "confidence": "High|Medium|Low",
            "reasoning": "string",
        },
    )

    return response


def extract_recipient(content):
    """Extracts the recipient from the document content."""
    response = _invoke_with_tools(
        messages=[
            {
                "role": "system",
                "content": "You are an expert in document analysis, specializing in identifying the intended recipients of documents.",
            },
            {
                "role": "user",
                "content": f"""Analyze the following document content and extract the name of the person or organization who received this document.

Instructions:
1. Carefully examine the document for recipient information, typically found near the top of the document.
2. Look for phrases like "To:", "Attn:", or "Dear" that often precede recipient names.
3. Check for addresses or other contact information that might indicate the recipient.
4. The recipient must be one of the following: Jérôme, Pauline, Grégoire, OLTMANNS, or WAX.
5. If the recipient is not explicitly stated, use contextual clues to determine the most likely recipient from the given list.
6. Provide a confidence level (High, Medium, Low) for your extraction.

Examples:
Input: "Dear Mr. OLTMANNS, We are pleased to inform you that your application has been accepted."
Output: {{"recipient": "OLTMANNS", "confidence": "High",
    "reasoning": "Directly addressed in the salutation of the document."}}

Input: "Invoice for services rendered to WAX Industries during Q2 2023"
Output: {{"recipient": "WAX", "confidence": "High",
    "reasoning": "WAX Industries mentioned as the client for the invoiced services."}}

Now, analyze this document content:

{content}

Provide your extraction using the push_extracted_recipient function.""",
            },
        ],
        tools=[
            {
                "type": "function",
                "function": {
                    "name": "push_extracted_recipient",
                    "description": "Push extracted recipient, confidence, and reasoning",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "recipient": {
                                "type": "string",
                                "description": "The name of the person or organization who received the document.",
                                "enum": [
                                    "Jérôme",
                                    "Pauline",
                                    "Grégoire",
                                    "OLTMANNS",
                                    "WAX",
                                ],
                            },
                            "confidence": {
                                "type": "string",
                                "enum": ["High", "Medium", "Low"],
                                "description": "Confidence level of the extraction.",
                            },
                            "reasoning": {
                                "type": "string",
                                "description": "Explanation for the chosen recipient and confidence level.",
                            },
                        },
                        "required": ["recipient", "confidence", "reasoning"],
                    },
                },
            }
        ],
        task_label="extract_recipient",
        fallback_hint={
            "recipient": "Jérôme|Pauline|Grégoire|OLTMANNS|WAX",
            "confidence": "High|Medium|Low",
            "reasoning": "string",
        },
    )

    return response


def analyze_document(content, max_retries=3):
    """
    Analyzes the document content to extract required information using the Llama model.

    :param content: The text content of the document.
    :param max_retries: Maximum number of retry attempts for each extraction (default is 3).
    :return: A dictionary containing extracted information and an incomplete_fields list.
    """
    extracted_info = {"incomplete_fields": []}

    # Extract subject with retry
    subject_info = retry_extraction(extract_subject, content, max_retries)
    if subject_info:
        extracted_info["subject"] = subject_info["subject"]
        print(
            f"{Fore.GREEN}Subject extracted:{Style.RESET_ALL} {subject_info['subject']}"
        )
        print(f"{Fore.CYAN}Reasoning:{Style.RESET_ALL} {subject_info['reasoning']}")
    else:
        extracted_info["subject"] = None
        extracted_info["incomplete_fields"].append("subject")
        print(
            f"{Fore.YELLOW}Subject extraction failed after retries. Marking as incomplete and continuing.{Style.RESET_ALL}"
        )

    # Extract date with retry
    date_info = retry_extraction(extract_date, content, max_retries)
    if date_info:
        extracted_info["date"] = date_info["date"]
        print(f"{Fore.GREEN}Date extracted:{Style.RESET_ALL} {date_info['date']}")
        print(f"{Fore.CYAN}Reasoning:{Style.RESET_ALL} {date_info['reasoning']}")
    else:
        extracted_info["date"] = None
        extracted_info["incomplete_fields"].append("date")
        print(
            f"{Fore.YELLOW}Date extraction failed after retries. Marking as incomplete and continuing.{Style.RESET_ALL}"
        )

    # Extract type with retry
    type_info = retry_extraction(extract_type, content, max_retries)
    if type_info:
        extracted_info["type"] = type_info["type"]
    else:
        extracted_info["type"] = "uncategorized"
        extracted_info["incomplete_fields"].append("type")
        print(
            f"{Fore.YELLOW}Document type extraction failed after retries. Defaulting to 'uncategorized'.{Style.RESET_ALL}"
        )

    # Extract emitter with retry
    emitter_info = retry_extraction(extract_emitter, content, max_retries)
    if emitter_info:
        extracted_info["emitter"] = emitter_info["emitter"]
        extracted_info["emitter_confidence"] = emitter_info["confidence"]
        print(
            f"{Fore.GREEN}Emitter extracted:{Style.RESET_ALL} {emitter_info['emitter']}"
        )
        print(f"{Fore.CYAN}Confidence:{Style.RESET_ALL} {emitter_info['confidence']}")
        print(f"{Fore.CYAN}Reasoning:{Style.RESET_ALL} {emitter_info['reasoning']}")
    else:
        extracted_info["emitter"] = None
        extracted_info["incomplete_fields"].append("emitter")
        print(
            f"{Fore.YELLOW}Emitter extraction failed after retries. Marking as incomplete and continuing.{Style.RESET_ALL}"
        )

    # Extract recipient with retry
    recipient_info = retry_extraction(extract_recipient, content, max_retries)
    if recipient_info:
        extracted_info["recipient"] = recipient_info["recipient"]
        extracted_info["recipient_confidence"] = recipient_info["confidence"]
        print(
            f"{Fore.GREEN}Recipient extracted:{Style.RESET_ALL} {recipient_info['recipient']}"
        )
        print(f"{Fore.CYAN}Confidence:{Style.RESET_ALL} {recipient_info['confidence']}")
        print(f"{Fore.CYAN}Reasoning:{Style.RESET_ALL} {recipient_info['reasoning']}")
    else:
        extracted_info["recipient"] = None
        extracted_info["incomplete_fields"].append("recipient")
        print(
            f"{Fore.YELLOW}Recipient extraction failed after retries. Marking as incomplete and continuing.{Style.RESET_ALL}"
        )

    # Validate date format when available
    raw_date = extracted_info.get("date")
    if raw_date:
        try:
            datetime.strptime(raw_date, "%Y-%m-%d")
        except ValueError as exc:
            print(
                f"{Fore.YELLOW}Extracted date '{raw_date}' is invalid: {exc}. Marking as incomplete.{Style.RESET_ALL}"
            )
            extracted_info["date"] = None
            if "date" not in extracted_info["incomplete_fields"]:
                extracted_info["incomplete_fields"].append("date")

    register_category(extracted_info.get("type"))

    print(f"{Fore.GREEN}Final extracted information:{Style.RESET_ALL}")
    for key, value in extracted_info.items():
        if key == "incomplete_fields":
            continue
        print(f"  {Fore.CYAN}{key}:{Style.RESET_ALL} {value}")

    if extracted_info["incomplete_fields"]:
        print(
            f"{Fore.YELLOW}Incomplete fields:{Style.RESET_ALL} {
                ', '.join(extracted_info['incomplete_fields'])}"
        )

    return extracted_info


# Main execution
if __name__ == "__main__":
    # Example usage
    sample_content = """
    INVOICE

    Invoice Number: INV-2023-001
    Date: 15/05/2023

    From:
    TechCorp Solutions
    123 Tech Street, Silicon Valley, CA 94000

    To:
    WAX Industries
    456 Innovation Avenue, San Francisco, CA 94101

    Description                     Quantity    Unit Price    Total
    ---------------------------------------------------------------
    Software Development Services      80 hrs     $150.00    $12,000.00
    Cloud Hosting (Monthly)               1       $500.00       $500.00
    ---------------------------------------------------------------
    Subtotal                                                $12,500.00
    Tax (8.5%)                                               $1,062.50
    ---------------------------------------------------------------
    Total Due                                               $13,562.50

    Please remit payment within 30 days.
    Thank you for your business!
    """

    result = analyze_document(sample_content)
    if result:
        print(
            f"{Fore.GREEN}Document analysis completed successfully.{
                Style.RESET_ALL}"
        )
    else:
        print(f"{Fore.RED}Document analysis failed.{Style.RESET_ALL}")

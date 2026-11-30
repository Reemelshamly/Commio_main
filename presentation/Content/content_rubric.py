"""Rubric definitions for Commio's Content & Structure category."""

RUBRIC_VERSION = "2.0"

DEFAULT_PRESENTATION_TYPE = "General speech"

PRESENTATION_TYPE_GUIDANCE = {
    "Academic presentation": (
        "Emphasize academic structure, clear objectives, careful explanations, "
        "and logical support for claims."
    ),
    "Business presentation": (
        "Emphasize a clear business message, supporting arguments, implications, "
        "and actionable recommendations."
    ),
    "Educational lesson": (
        "Emphasize teaching effectiveness and instructional sequence. Treat "
        "purposeful repetition, modeled examples, learner-directed questions, "
        "demonstrations, scaffolding, and recaps as potentially useful teaching "
        "techniques rather than automatic weaknesses."
    ),
    "Tutorial / Demonstration": (
        "Emphasize clear steps, usable explanations, procedural order where "
        "necessary, and enough detail for the audience to follow or reproduce "
        "the demonstration."
    ),
    "General speech": (
        "Emphasize message clarity, coherence, organization, and a suitable close."
    ),
}

CRITERIA = [
    {
        "id": "objective_alignment",
        "name": "Alignment with Presentation Objectives",
        "description": "How well the presentation addresses the objectives supplied by the user.",
        "assessable_requires": ["objectives"],
        "weight": 1.0,
        "levels": {
            1: "The supplied objectives are largely unaddressed.",
            2: "Only a small part of the objectives is addressed.",
            3: "Some objectives are addressed, but important gaps remain.",
            4: "Most objectives are clearly addressed with minor gaps.",
            5: "All supplied objectives are clearly and substantively addressed."
        }
    },
    {
        "id": "organization",
        "name": "Organization and Structure",
        "description": "Whether the content has a suitable beginning, body, and ending and is arranged coherently.",
        "assessable_requires": [],
        "weight": 1.0,
        "levels": {
            1: "No discernible organization; ideas appear in a confusing order.",
            2: "Organization is weak and several sections are difficult to follow.",
            3: "A basic structure is present, though some sections or ordering could improve.",
            4: "The presentation is well organized with a clear overall structure.",
            5: "The structure is purposeful and makes the message easy to understand."
        }
    },
    {
        "id": "main_idea_clarity",
        "name": "Clarity of Main Ideas",
        "description": "Whether central messages can be identified and understood from the transcript.",
        "assessable_requires": [],
        "weight": 1.0,
        "levels": {
            1: "Main ideas are very difficult to identify or understand.",
            2: "Several central ideas are vague or poorly expressed.",
            3: "The main ideas are mostly understandable but some need clarification.",
            4: "Main ideas are clear and distinguishable.",
            5: "Main ideas are exceptionally clear, focused, and easy to retain."
        }
    },
    {
        "id": "logical_flow",
        "name": "Logical Flow",
        "description": "Whether ideas build on each other and transitions make relationships understandable.",
        "assessable_requires": [],
        "weight": 1.0,
        "levels": {
            1: "Ideas are disconnected or the sequence is confusing.",
            2: "Several links between ideas are missing or unclear.",
            3: "The sequence is generally understandable with some gaps.",
            4: "Ideas progress coherently with mostly clear transitions.",
            5: "The progression is coherent, purposeful, and easy to follow."
        }
    },
    {
        "id": "explanation_quality",
        "name": "Explanation Quality",
        "description": "Whether ideas are explained sufficiently for the intended audience.",
        "assessable_requires": [],
        "weight": 1.0,
        "levels": {
            1: "Ideas are mostly asserted without explanation.",
            2: "Explanations are often incomplete or difficult to understand.",
            3: "Explanations are adequate overall but some points need more detail.",
            4: "Explanations are clear and usually provide enough detail.",
            5: "Explanations are clear, well-developed, and appropriately tailored to the audience."
        }
    },
    {
        "id": "examples",
        "name": "Use of Examples",
        "description": "Whether examples are used effectively where they would help explain important ideas.",
        "assessable_requires": [],
        "weight": 1.0,
        "levels": {
            1: "Important ideas need examples but none are provided.",
            2: "Examples are rare, vague, or poorly connected to the ideas.",
            3: "Some useful examples are present, though some explanations could benefit from examples.",
            4: "Examples generally clarify or support important ideas.",
            5: "Well-chosen examples consistently make abstract or complex ideas easier to understand."
        }
    },
    {
        "id": "repetition_and_detail",
        "name": "Repetition and Unnecessary Detail",
        "description": "Whether avoidable repetition or digressions reduce focus. Repetition for emphasis is not automatically a weakness.",
        "assessable_requires": [],
        "weight": 1.0,
        "levels": {
            1: "Frequent unnecessary repetition or digressions substantially obscure the message.",
            2: "Several unnecessary repetitions or digressions reduce focus.",
            3: "Some repetition or detours occur but do not substantially obscure the message.",
            4: "Content is focused with little unnecessary repetition.",
            5: "Content is concise and purposeful; repetition, when present, serves a clear purpose."
        }
    },
    {
        "id": "conclusion_and_takeaways",
        "name": "Conclusion and Key Takeaways",
        "description": "Whether the ending provides an appropriate close and reinforces the main message.",
        "assessable_requires": [],
        "weight": 1.0,
        "levels": {
            1: "No meaningful conclusion or takeaway is identifiable.",
            2: "The ending is abrupt or only weakly reinforces the message.",
            3: "A basic ending is present but takeaways could be clearer.",
            4: "The conclusion summarizes the message and provides useful takeaways.",
            5: "The conclusion synthesizes the presentation and leaves clear, memorable takeaways."
        }
    },
]

CRITERION_IDS = {c["id"] for c in CRITERIA}
CRITERIA_BY_ID = {c["id"]: c for c in CRITERIA}

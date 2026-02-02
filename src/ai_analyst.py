import logging
import json
from typing import Dict, List, Optional
from openai import OpenAI

logger = logging.getLogger(__name__)

# Default configuration
DEFAULT_BASE_URL = "https://api.openai.com/v1"
DEFAULT_MODEL = "gpt-4o-mini"


class AIAnalyst:
    """
    AI-powered paper analysis using OpenAI-compatible APIs.
    
    Supports any OpenAI-compatible API service:
    - OpenAI: base_url="https://api.openai.com/v1"
    - OpenRouter: base_url="https://openrouter.ai/api/v1"
    - Ollama: base_url="http://localhost:11434/v1"
    - vLLM: base_url="http://localhost:8000/v1"
    - Together AI: base_url="https://api.together.xyz/v1"
    """

    def __init__(
        self,
        api_key: str,
        base_url: Optional[str] = None,
        model: Optional[str] = None,
    ):
        """
        Initialize the AI analyst.
        
        Args:
            api_key: API key for the service
            base_url: OpenAI-compatible API base URL
            model: Model identifier
        """
        self.base_url = base_url or DEFAULT_BASE_URL
        self.model = model or DEFAULT_MODEL

        self.client = OpenAI(
            api_key=api_key,
            base_url=self.base_url,
        )

        logger.info(f"AI Analyst initialized: {self.base_url} using {self.model}")

    def _parse_json_response(self, content: str) -> dict:
        """Parse JSON from response, handling markdown code blocks."""
        if not content:
            raise ValueError("Empty response content")

        if "```json" in content:
            content = content.split("```json")[1].split("```")[0].strip()
        elif "```" in content:
            parts = content.split("```")
            if len(parts) >= 2:
                content = parts[1].strip()

        return json.loads(content)

    def _call_llm(self, prompt: str) -> str:
        """Make LLM API call with JSON mode."""
        try:
            completion = self.client.chat.completions.create(
                model=self.model,
                messages=[{"role": "user", "content": prompt}],
                response_format={"type": "json_object"}
            )
            return completion.choices[0].message.content or ""
        except Exception as e:
            logger.error(f"LLM call failed: {e}")
            raise

    def generate_summary(
        self,
        paper_title: str,
        paper_text: str,
        sections: Optional[List[Dict]] = None
    ) -> Dict:
        """
        Generates a structured summary of the paper.
        
        Args:
            paper_title: Title of the paper
            paper_text: Full text or abstract
            sections: Optional list of {heading, level, content} dicts from PDF ToC
            
        Returns:
            Dict with keys: summary, contributions, limitations, relevance_score, section_summaries
        """
        # Build section context for the prompt - preserve original hierarchy
        section_context = ""
        section_list_for_prompt = ""
        if sections:
            section_context = "\n\nDocument Structure (from PDF Table of Contents):\n"
            for i, s in enumerate(sections[:15]):  # Limit sections
                heading = s.get('heading', 'Untitled')
                level = s.get('level', 1)
                indent = "  " * (level - 1)
                content_preview = s.get('content', '')[:400]
                section_context += f"\n{indent}[Level {level}] {heading}\n{indent}{content_preview}...\n"
                section_list_for_prompt += f'{{"heading": "{heading}", "level": {level}}}, '

        # Build the prompt - ask AI to summarize the GIVEN sections
        if sections:
            section_instruction = f"""- "section_summaries": A list of objects summarizing EACH of the following sections from the document's Table of Contents. 
  For each section, include: "heading" (exact heading from ToC), "level" (1 or 2), and "summary" (1-2 sentences).
  Sections to summarize: [{section_list_for_prompt.rstrip(', ')}]
  Keep the exact headings and levels as provided. Summarize ALL listed sections."""
        else:
            section_instruction = '- "section_summaries": A list of objects, each with "heading", "level" (use 1), and "summary" (1-2 sentences) for the main sections (Introduction, Method, Results, etc.). Include 4-6 key sections.'

        prompt = f"""You are an expert academic researcher. Analyze the following paper and provide a structured summary.

Paper Title: {paper_title}

Text content:
{paper_text[:12000]}
{section_context}

Return a valid JSON object with the following keys:
- "summary": A list of 3-5 bullet points summarizing the core idea.
- "contributions": A list of key technical contributions (be specific).
- "limitations": A list of limitations or future work mentioned.
- "relevance_score": An integer from 1-10 indicating research impact (10 is seminal).
{section_instruction}

Return ONLY valid JSON, no other text."""

        try:
            content = self._call_llm(prompt)
            result = self._parse_json_response(content)
            
            # Ensure all expected keys exist
            result.setdefault('summary', ['Analysis completed.'])
            result.setdefault('contributions', [])
            result.setdefault('limitations', [])
            result.setdefault('relevance_score', 5)
            result.setdefault('section_summaries', [])
            
            return result

        except Exception as e:
            logger.error(f"AI Summary generation failed: {e}")
            return {
                "summary": ["Analysis failed."],
                "contributions": [],
                "limitations": [],
                "relevance_score": 0,
                "section_summaries": []
            }

    def rank_recommendations(
        self,
        root_title: str,
        root_abstract: str,
        candidates: List[Dict]
    ) -> List[Dict]:
        """
        Ranks candidate papers based on relevance to the root paper.
        
        Args:
            root_title: Title of the root paper
            root_abstract: Abstract or summary
            candidates: List of paper dicts with 'id', 'title', 'abstract', 'url'
            
        Returns:
            List of top recommended papers with 'ai_reason' field added
        """
        if not candidates:
            return []

        # Prepare candidate list - include more context per paper
        # Sort by citation count before truncating (most cited first)
        sorted_candidates = sorted(
            candidates, 
            key=lambda x: -(x.get('citation_count') or 0)
        )
        
        candidate_text = ""
        for i, p in enumerate(sorted_candidates[:25]):  # Top 25 by citations
            abstract = (p.get('abstract') or '')[:400]  # More context
            cite_count = p.get('citation_count') or 0
            year = p.get('year') or 'Unknown'
            candidate_text += f"ID: {p['id']}\nTitle: {p['title']}\nYear: {year}, Citations: {cite_count}\nAbstract: {abstract}\n\n"

        prompt = f"""You are an expert research advisor. I am studying this paper:

Title: "{root_title}"

Abstract/Content:
{root_abstract}

Below are papers that cite or are cited by this paper. Select the TOP 5 most relevant papers I should read to deeply understand this research area.

Prioritize:
1. Foundational/seminal works that introduce key concepts used in the root paper
2. Methodologically similar papers that could provide implementation insights
3. Recent papers that extend or improve upon the root paper's approach
4. Papers that address limitations mentioned in the root paper

Avoid recommending papers that seem unrelated to the core topic (e.g., different domains, tangential applications).

Candidates:
{candidate_text}

Return a valid JSON object with a key "recommendations" containing a list of 5 objects.
Each object must have:
- "id": The exact paper ID from the list above
- "reason": A specific sentence explaining what I'll learn and why it's relevant to the root paper

Return ONLY valid JSON, no other text."""

        try:
            content = self._call_llm(prompt)
            result = self._parse_json_response(content)

            # Map back to full paper objects
            ranked_papers = []
            rec_map = {r['id']: r['reason'] for r in result.get('recommendations', [])}

            for p in candidates:
                if p['id'] in rec_map:
                    p['ai_reason'] = rec_map[p['id']]
                    ranked_papers.append(p)

            return ranked_papers

        except Exception as e:
            logger.error(f"AI Ranking failed: {e}")
            # Fallback: return top 5 by citation count
            return sorted(candidates, key=lambda x: -(x.get('citation_count') or 0))[:5]

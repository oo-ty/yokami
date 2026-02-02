import logging
import re
from typing import Optional, Dict
from collections import deque
from datetime import datetime
from .db_manager import DatabaseManager
from .api_clients import SemanticScholarClient
import openreview

logger = logging.getLogger(__name__)


class GraphManager:
    """
    Manages citation graph building and enrichment.
    
    PDF parsing is handled externally - this class accepts parsed PDF data
    or resolves papers via Semantic Scholar.
    """
    
    def __init__(self, db_path="data/citations.db", s2_api_key: Optional[str] = None):
        self.db = DatabaseManager(db_path)
        self.s2_client = SemanticScholarClient(api_key=s2_api_key, db_manager=self.db)
        self.or_client = openreview.Client(baseurl='https://api.openreview.net')

    def resolve_paper_id(self, input_str: str) -> Optional[str]:
        """
        Resolve user input to a Semantic Scholar paper ID.
        
        Handles:
        - ArXiv IDs (e.g., "2405.18234")
        - Semantic Scholar URLs
        - Paper titles (search)
        
        For PDFs, use resolve_pdf_to_id() with parsed PDF data instead.
        """
        # Check if it's an ArXiv ID (e.g., 2405.18234)
        arxiv_match = re.search(r'(\d{4}\.\d{4,5})', input_str)
        if arxiv_match:
            arxiv_id = "arXiv:" + arxiv_match.group(1)
            logger.info(f"Detected ArXiv ID: {arxiv_id}")
            paper = self.s2_client.get_paper_details(arxiv_id)
            return paper['paperId'] if paper else None

        # Check if it's a Semantic Scholar URL
        if "semanticscholar.org" in input_str:
            match = re.search(r'([a-f0-9]{40})', input_str)
            if match:
                return match.group(1)

        # Fallback: Search by title
        logger.info(f"Searching for paper by title: {input_str}")
        paper = self.s2_client.search_paper(input_str)
        return paper['paperId'] if paper else None

    def resolve_pdf_to_id(self, pdf_data: Dict) -> Optional[str]:
        """
        Try to resolve parsed PDF data to a Semantic Scholar paper ID.
        
        Args:
            pdf_data: Dict with 'title' and optionally other metadata
            
        Returns:
            Paper ID if found, None otherwise
        """
        title = pdf_data.get('title')
        if not title:
            return None
            
        logger.info(f"Searching S2 for PDF title: '{title}'")
        found_paper = self.s2_client.search_paper(title)
        if found_paper:
            logger.info(f"Matched PDF to S2ID: {found_paper['paperId']}")
            return found_paper['paperId']
        
        return None

    def build_graph(
        self,
        paper_id: Optional[str] = None,
        pdf_data: Optional[Dict] = None,
        source_url: str = "",
        max_depth: int = 1,
        max_papers: int = 50
    ):
        """
        Build citation graph using BFS traversal.
        
        Args:
            paper_id: Semantic Scholar paper ID (if known)
            pdf_data: Parsed PDF data dict (for unresolved PDFs)
            source_url: Original input URL/path (for reference)
            max_depth: How deep to traverse citations
            max_papers: Maximum papers to fetch
        """
        # Case 1: We have a resolved paper ID
        if paper_id and paper_id != "PDF_ROOT":
            logger.info(f"Building graph from S2 paper: {paper_id}")
            queue = deque([(paper_id, 0)])
            visited = set()
        
        # Case 2: Unresolved PDF - use extracted references
        elif pdf_data:
            logger.info("Building graph from parsed PDF references...")
            
            # Create root node for the PDF
            root_paper = {
                'paperId': 'ROOT_PDF',
                'title': pdf_data.get('title', 'Input PDF'),
                'abstract': pdf_data.get('full_text', '')[:2000],  # Store excerpt as abstract
                'venue': 'Local File',
                'year': datetime.now().year,
                'citationCount': 0,
                'url': source_url
            }
            self.db.add_paper(root_paper)
            
            queue = deque()
            visited = set(['ROOT_PDF'])
            
            # Resolve extracted reference strings to paper IDs
            raw_refs = pdf_data.get('references', [])
            logger.info(f"Resolving {len(raw_refs)} extracted references...")
            
            for ref_text in raw_refs[:15]:  # Limit to avoid API rate limits
                found_paper = self.s2_client.search_paper(ref_text)
                if found_paper:
                    self.db.add_citation('ROOT_PDF', found_paper['paperId'])
                    self.db.add_paper(found_paper)
                    queue.append((found_paper['paperId'], 1))
        else:
            logger.error("No paper_id or pdf_data provided")
            return

        # BFS traversal
        count = 0
        while queue and count < max_papers:
            current_id, depth = queue.popleft()

            if current_id in visited:
                continue

            visited.add(current_id)
            count += 1

            # Fetch paper details
            logger.info(f"Processing {current_id} (Depth {depth})")
            paper = self.s2_client.get_paper_details(current_id)
            if not paper:
                continue

            self.db.add_paper(paper)

            # Process citations/references if within depth limit
            if depth < max_depth:
                # Citations (papers that cite this one)
                for citation in paper.get('citations', []):
                    child_id = citation.get('paperId')
                    if child_id:
                        self.db.add_citation(child_id, current_id)
                        self.db.add_paper(citation)
                        if child_id not in visited:
                            queue.append((child_id, depth + 1))

                # References (papers this one cites)
                for reference in paper.get('references', []):
                    parent_id = reference.get('paperId')
                    if parent_id:
                        self.db.add_citation(current_id, parent_id)
                        self.db.add_paper(reference)
                        if parent_id not in visited:
                            queue.append((parent_id, depth + 1))

    def enrich_with_openreview(self):
        """
        Check OpenReview for acceptance/rejection status of papers.
        """
        papers = self.db.get_all_papers()
        logger.info(f"Enriching {len(papers)} papers with OpenReview data...")

        for paper in papers:
            # Skip if already checked or too old for OpenReview
            if paper['openreview_status'] or (paper['year'] and paper['year'] < 2016):
                continue

            try:
                notes = self.or_client.get_notes(content={'title': paper['title']})
                if not notes:
                    continue

                forum_note = notes[0]
                venue = forum_note.content.get('venue', {}).get('value')
                if not venue and 'venue' in forum_note.content:
                    venue = forum_note.content['venue']

                # Determine status from venue string
                status = "Submitted"
                if venue:
                    if "Reject" in venue:
                        status = "Rejected"
                    elif any(x in venue for x in ["Accept", "Conference", "NeurIPS", "ICLR", "ICML"]):
                        status = "Accepted"

                logger.info(f"OpenReview: {paper['title'][:30]}... -> {status}")
                self.db.update_openreview_info(paper['id'], status, venue)

            except Exception as e:
                logger.debug(f"OpenReview lookup failed for {paper['id']}: {e}")

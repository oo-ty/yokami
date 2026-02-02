import logging
import os
import re
import hashlib
from typing import List, Optional, Dict
from io import BytesIO

import fitz  # PyMuPDF
import requests
from docling.document_converter import DocumentConverter, PdfFormatOption
from docling.datamodel.pipeline_options import PdfPipelineOptions
from docling.datamodel.base_models import InputFormat

logger = logging.getLogger(__name__)


class PDFParser:
    def __init__(self, artifacts_dir="data/artifacts", papers_dir="data/papers"):
        self.artifacts_dir = artifacts_dir
        self.papers_dir = papers_dir
        os.makedirs(self.papers_dir, exist_ok=True)

        # Configure Docling pipeline for images
        self.pipeline_options = PdfPipelineOptions()
        self.pipeline_options.generate_picture_images = True
        self.pipeline_options.generate_table_images = True
        self.pipeline_options.images_scale = 2.0

        self.converter = DocumentConverter(
            format_options={
                InputFormat.PDF: PdfFormatOption(pipeline_options=self.pipeline_options)
            }
        )

    def parse_pdf(self, source: str) -> Dict:
        """
        Parses a PDF from a URL or local file path.
        
        Returns:
            Dict with keys:
            - title: Paper title
            - references: List of reference strings
            - full_text: Full markdown content
            - sections: List of {heading, level, page, content} from PDF bookmarks
            - images: List of {path, caption, hash} dicts
            - local_path: Path to downloaded/local PDF
        """
        local_pdf_path = self._download_or_locate(source)
        if not local_pdf_path:
            return self._empty_result()

        try:
            # Use PyMuPDF for bookmarks/ToC and text extraction
            logger.info(f"Extracting structure from {local_pdf_path} with PyMuPDF...")
            sections = self._extract_sections_from_bookmarks(local_pdf_path)
            
            # Use Docling for images and markdown export
            logger.info(f"Converting PDF with Docling for images...")
            result = self.converter.convert(local_pdf_path)
            doc = result.document
            md_content = doc.export_to_markdown()

            # Extract other data
            title = self._extract_title_from_md(md_content)
            references = self._extract_references_from_md(md_content)
            images = self._extract_images_with_captions(doc, local_pdf_path, md_content)

            # If no bookmarks found, fall back to markdown-based extraction
            if not sections:
                logger.info("No PDF bookmarks found, falling back to markdown headers")
                sections = self._extract_sections_from_md(md_content)

            return {
                'title': title,
                'references': references,
                'full_text': md_content,
                'sections': sections,
                'images': images,
                'local_path': local_pdf_path
            }

        except Exception as e:
            logger.error(f"PDF parsing failed: {e}")
            import traceback
            traceback.print_exc()
            return self._empty_result()

    def _extract_sections_from_bookmarks(self, pdf_path: str) -> List[Dict]:
        """
        Extract sections using PDF bookmarks (Table of Contents).
        Uses PyMuPDF to get bookmarks and extract text for each section.
        
        Returns list of {heading, level, page, content} dicts.
        """
        sections = []
        
        try:
            doc = fitz.open(pdf_path)
            toc = doc.get_toc()  # Returns list of [level, title, page]
            
            if not toc:
                logger.info("PDF has no bookmarks/ToC")
                doc.close()
                return []
            
            logger.info(f"Found {len(toc)} bookmarks in PDF")
            
            # Build section list with page ranges
            toc_entries = []
            for level, title, page in toc:
                # Clean up title
                title = title.strip()
                if not title:
                    continue
                    
                toc_entries.append({
                    'heading': title,
                    'level': level,
                    'page': page,  # 1-indexed
                    'content': ''
                })
            
            # Extract text for each section based on page ranges
            for i, entry in enumerate(toc_entries):
                start_page = entry['page'] - 1  # Convert to 0-indexed
                
                # End page is start of next section, or end of document
                if i + 1 < len(toc_entries):
                    end_page = toc_entries[i + 1]['page'] - 1
                else:
                    end_page = len(doc)
                
                # Extract text from page range
                text_parts = []
                for page_num in range(start_page, min(end_page + 1, len(doc))):
                    page = doc[page_num]
                    text_parts.append(page.get_text())
                
                content = '\n'.join(text_parts).strip()
                
                # Limit content length for each section
                entry['content'] = content[:3000] if len(content) > 3000 else content
                
                # Skip empty sections and references
                if entry['content'] and entry['heading'].lower() not in ('references', 'bibliography'):
                    sections.append(entry)
            
            doc.close()
            logger.info(f"Extracted {len(sections)} sections from PDF bookmarks")
            
        except Exception as e:
            logger.warning(f"Failed to extract bookmarks: {e}")
            return []
        
        return sections

    def _empty_result(self) -> Dict:
        """Return empty result structure."""
        return {
            'title': None,
            'references': [],
            'full_text': '',
            'sections': [],
            'images': [],
            'local_path': None
        }

    def _download_or_locate(self, source: str) -> Optional[str]:
        """Download PDF from URL or verify local path exists."""
        if source.startswith("http://") or source.startswith("https://"):
            logger.info(f"Downloading PDF from {source}...")
            try:
                response = requests.get(source, stream=True)
                response.raise_for_status()

                filename = re.sub(r'[^a-zA-Z0-9]', '_', source.split('/')[-1])
                if not filename.lower().endswith('.pdf'):
                    filename += ".pdf"

                local_pdf_path = os.path.join(self.papers_dir, filename)

                with open(local_pdf_path, 'wb') as f:
                    for chunk in response.iter_content(chunk_size=8192):
                        f.write(chunk)

                logger.info(f"Saved PDF to {local_pdf_path}")
                return local_pdf_path

            except Exception as e:
                logger.error(f"Failed to download PDF: {e}")
                return None
        else:
            if os.path.isfile(source):
                logger.info(f"Using local PDF file: {source}")
                return source
            else:
                logger.error(f"Local file not found: {source}")
                return None

    def _extract_images_with_captions(self, doc, local_pdf_path: str, md_content: str) -> List[Dict]:
        """
        Extract images with captions and deduplicate using perceptual hashing.
        Filters out small images (icons, equations) that aren't useful figures.
        """
        # Minimum dimensions for a useful figure/table
        MIN_WIDTH = 200
        MIN_HEIGHT = 100
        MIN_AREA = 50000  # e.g. 250x200
        
        paper_safe_name = os.path.basename(local_pdf_path).replace('.pdf', '')
        paper_safe_name = re.sub(r'[^a-zA-Z0-9]', '_', paper_safe_name)

        paper_artifacts_dir = os.path.join(self.artifacts_dir, paper_safe_name)
        if os.path.exists(paper_artifacts_dir):
            import shutil
            shutil.rmtree(paper_artifacts_dir)
        os.makedirs(paper_artifacts_dir, exist_ok=True)

        # Extract captions from markdown
        figure_captions = self._extract_captions_from_md(md_content, 'figure')
        table_captions = self._extract_captions_from_md(md_content, 'table')

        images = []
        seen_hashes = set()
        skipped_small = 0

        # Process figures
        for i, picture in enumerate(doc.pictures):
            try:
                img = picture.get_image(doc)
                if img:
                    # Filter small images
                    w, h = img.size
                    if w < MIN_WIDTH or h < MIN_HEIGHT or (w * h) < MIN_AREA:
                        skipped_small += 1
                        continue
                    
                    img_hash = self._compute_image_hash(img)
                    
                    if img_hash in seen_hashes:
                        continue
                    seen_hashes.add(img_hash)

                    img_path = os.path.join(paper_artifacts_dir, f"figure_{i}.png")
                    img.save(img_path)

                    caption = figure_captions.get(i) or figure_captions.get(i + 1) or ""
                    
                    images.append({
                        'path': os.path.abspath(img_path),
                        'caption': caption,
                        'hash': img_hash,
                        'type': 'figure',
                        'index': i,
                        'width': w,
                        'height': h
                    })
            except Exception as e:
                logger.warning(f"Failed to extract figure {i}: {e}")

        # Process tables
        for i, table in enumerate(doc.tables):
            try:
                if hasattr(table, 'get_image'):
                    img = table.get_image(doc)
                    if img:
                        w, h = img.size
                        # Tables can be wider and shorter, use different threshold
                        if w < 150 or h < 50 or (w * h) < 20000:
                            skipped_small += 1
                            continue
                        
                        img_hash = self._compute_image_hash(img)
                        
                        if img_hash in seen_hashes:
                            continue
                        seen_hashes.add(img_hash)

                        img_path = os.path.join(paper_artifacts_dir, f"table_{i}.png")
                        img.save(img_path)

                        caption = table_captions.get(i) or table_captions.get(i + 1) or ""
                        
                        images.append({
                            'path': os.path.abspath(img_path),
                            'caption': caption,
                            'hash': img_hash,
                            'type': 'table',
                            'index': i,
                            'width': w,
                            'height': h
                        })
            except Exception:
                pass

        if skipped_small:
            logger.info(f"Skipped {skipped_small} small images (icons/equations)")
        logger.info(f"Extracted {len(images)} useful images")
        return images

    def _compute_image_hash(self, img) -> str:
        """Compute perceptual hash for image deduplication."""
        try:
            small = img.resize((8, 8)).convert('L')
            pixels = list(small.getdata())
            avg = sum(pixels) / len(pixels)
            bits = ''.join('1' if p > avg else '0' for p in pixels)
            return hex(int(bits, 2))[2:].zfill(16)
        except Exception:
            buffer = BytesIO()
            img.save(buffer, format='PNG')
            return hashlib.md5(buffer.getvalue()).hexdigest()[:16]

    def _extract_captions_from_md(self, md_content: str, caption_type: str) -> Dict[int, str]:
        """Extract figure/table captions from markdown content."""
        captions = {}
        
        if caption_type == 'figure':
            pattern = re.compile(
                r'(?:Figure|Fig\.?)\s*(\d+)[:\.\s]+(.+?)(?:\n|$)',
                re.IGNORECASE
            )
        else:
            pattern = re.compile(
                r'Table\s*(\d+)[:\.\s]+(.+?)(?:\n|$)',
                re.IGNORECASE
            )

        for match in pattern.finditer(md_content):
            try:
                idx = int(match.group(1))
                caption = match.group(2).strip()
                caption = re.sub(r'\*+', '', caption)
                caption = caption[:500]
                captions[idx] = caption
            except (ValueError, IndexError):
                continue

        return captions

    def _extract_sections_from_md(self, md_content: str) -> List[Dict]:
        """
        Fallback: Extract sections from markdown headers when no PDF bookmarks exist.
        """
        sections = []
        lines = md_content.split('\n')
        
        current_section = None
        content_lines = []
        
        for line in lines:
            heading_match = re.match(r'^(#{1,4})\s+(.+)$', line)
            
            if heading_match:
                if current_section:
                    current_section['content'] = '\n'.join(content_lines).strip()
                    if current_section['content']:
                        sections.append(current_section)
                
                level = len(heading_match.group(1))
                heading = heading_match.group(2).strip()
                
                if heading.lower() not in ('references', 'bibliography', 'citations'):
                    current_section = {
                        'heading': heading,
                        'level': level,
                        'page': 0,  # Unknown from markdown
                        'content': ''
                    }
                    content_lines = []
                else:
                    current_section = None
                    content_lines = []
            elif current_section is not None:
                content_lines.append(line)
        
        if current_section:
            current_section['content'] = '\n'.join(content_lines).strip()
            if current_section['content']:
                sections.append(current_section)

        logger.info(f"Extracted {len(sections)} sections from markdown")
        return sections

    def _extract_title_from_md(self, md_content: str) -> Optional[str]:
        """Extract title from first H1/H2 header."""
        lines = md_content.split('\n')

        for line in lines[:50]:
            clean = line.strip()
            if clean.startswith('# ') or clean.startswith('## '):
                title_candidate = clean.lstrip('#').strip()
                if 5 < len(title_candidate) < 300:
                    logger.info(f"Found title: '{title_candidate}'")
                    return title_candidate

        return None

    def _extract_references_from_md(self, md_content: str) -> List[str]:
        """Extract references section from markdown."""
        lines = md_content.split('\n')
        citations = []
        in_references = False

        header_pattern = re.compile(r'^#+\s*(References|Bibliography|Citations)', re.IGNORECASE)

        for line in lines:
            if header_pattern.match(line):
                in_references = True
                continue

            if in_references:
                if line.startswith('#'):
                    break

                clean_line = line.strip()
                if len(clean_line) > 20:
                    clean_line = re.sub(r'^(\d+\.|- |\[\d+\])\s*', '', clean_line)
                    citations.append(clean_line)

        logger.info(f"Extracted {len(citations)} references")
        return citations

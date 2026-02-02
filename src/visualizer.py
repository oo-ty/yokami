import os
import re
import base64
from typing import Dict, List, Optional, Set
from .db_manager import DatabaseManager


def get_arxiv_url(paper: Dict) -> Optional[str]:
    """
    Extract or construct arXiv URL from paper data.
    Prefers arXiv links, falls back to Semantic Scholar URL.
    """
    url = paper.get('url') or ''
    
    # Already an arXiv URL
    if 'arxiv.org' in url:
        return url
    
    # Check raw metadata for arXiv ID
    raw = paper.get('raw_metadata')
    if raw:
        try:
            import json
            metadata = json.loads(raw) if isinstance(raw, str) else raw
            
            # Check externalIds
            ext_ids = metadata.get('externalIds', {})
            if ext_ids.get('ArXiv'):
                return f"https://arxiv.org/abs/{ext_ids['ArXiv']}"
        except:
            pass
    
    # Try to extract arXiv ID from paper ID or URL
    arxiv_match = re.search(r'(\d{4}\.\d{4,5})', str(paper.get('id', '')) + url)
    if arxiv_match:
        return f"https://arxiv.org/abs/{arxiv_match.group(1)}"
    
    # Fall back to whatever URL we have
    return url if url else None


class GraphVisualizer:
    def __init__(self, db_path="data/citations.db"):
        self.db = DatabaseManager(db_path)

    def generate_dashboard(
        self,
        ai_summary: Optional[Dict] = None,
        ai_recommendations: Optional[List[Dict]] = None,
        artifacts: Optional[List[Dict]] = None,
        output_file: str = "citation_report.html",
        root_paper_id: Optional[str] = None,
        citation_stats: Optional[Dict] = None,
        recommended_ids: Optional[Set[str]] = None,
        root_affiliations: Optional[List[str]] = None,
        data_completeness: Optional[Dict] = None
    ):
        """
        Generates a clean dashboard with:
        - Left: Current paper analysis (AI + modal for figures)
        - Right: Related papers with citation direction and integrated recommendations
        - No page scroll - both sides have fixed height with internal scroll
        """
        # Get papers with citation direction
        if root_paper_id:
            papers = self.db.get_related_papers_with_direction(root_paper_id)
            root = self.db.get_paper(root_paper_id)
        else:
            papers = self.db.get_related_papers_with_direction('ROOT_PDF')
            root = self.db.get_paper('ROOT_PDF')

        # Get stats if not provided
        if not citation_stats and root_paper_id:
            citation_stats = self.db.get_citation_stats(root_paper_id)
        
        citation_stats = citation_stats or {'num_references': 0, 'num_cited_by': 0}
        recommended_ids = recommended_ids or set()
        data_completeness = data_completeness or {}
        
        # Build recommended IDs from ai_recommendations if not provided
        if not recommended_ids and ai_recommendations:
            recommended_ids = {r['id'] for r in ai_recommendations if r.get('id')}
        
        # Ensure recommended_ids is a set
        recommended_ids = recommended_ids or set()

        # Sort: recommended first, then by citation count
        papers.sort(key=lambda x: (
            x['id'] not in recommended_ids,
            -(x.get('citation_count') or 0)
        ))

        # Build sections
        summary_html = self._build_summary_section(ai_summary)
        gallery_button_html, gallery_modal_html = self._build_gallery_modal(artifacts)
        table_html = self._build_papers_table(papers, recommended_ids, ai_recommendations)

        # Root paper title for header
        root_title = root.get('title', 'Citation Analysis') if root else 'Citation Analysis'
        
        # Build affiliation string for header
        affil_html = ''
        if root_affiliations:
            # De-duplicate and join
            unique_affils = list(dict.fromkeys(root_affiliations))[:3]  # Max 3
            affil_html = f'<span class="root-affiliation">🏛️ {", ".join(unique_affils)}</span>'

        # Build data completeness tooltip
        completeness_html = ''
        if data_completeness:
            abstract_pct = data_completeness.get('abstract_pct', 0)
            affil_pct = data_completeness.get('affiliations_pct', 0)
            total = data_completeness.get('total', 0)
            # Color based on completeness
            color = 'success' if abstract_pct >= 70 else ('warning' if abstract_pct >= 40 else 'secondary')
            completeness_html = f'''
            <span class="badge bg-{color} ms-2" 
                  title="Data Quality: {data_completeness.get('with_abstract', 0)}/{total} abstracts, {data_completeness.get('with_affiliations', 0)}/{total} affiliations"
                  style="cursor: help;">
                📊 {abstract_pct}% complete
            </span>'''

        html = f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{root_title[:60]} - Analysis</title>
    <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.0/dist/css/bootstrap.min.css" rel="stylesheet">
    <link rel="stylesheet" href="https://cdn.datatables.net/1.13.7/css/dataTables.bootstrap5.min.css">
    <style>
        html, body {{
            height: 100%;
            margin: 0;
        }}
        body {{ background-color: #f8f9fa; }}
        .card {{ border: none; box-shadow: 0 0.125rem 0.25rem rgba(0,0,0,0.075); }}
        .citation-badge {{ 
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            color: white;
            padding: 0.25rem 0.5rem;
            border-radius: 0.25rem;
            font-weight: 500;
        }}
        .recommended-row {{ background-color: #d4edda !important; }}
        .main-container {{
            height: calc(100vh - 56px);
            display: flex;
            flex-direction: row;
            overflow: hidden;
        }}
        .left-panel {{
            width: 33%;
            min-width: 350px;
            padding: 1rem;
            overflow-y: auto;
            border-right: 1px solid #dee2e6;
        }}
        .right-panel {{
            flex: 1;
            display: flex;
            flex-direction: column;
            padding: 1rem;
            overflow: hidden;
        }}
        .table-card {{
            flex: 1;
            display: flex;
            flex-direction: column;
            overflow: hidden;
        }}
        .table-card .card-body {{
            flex: 1;
            overflow: auto;
            padding: 0;
        }}
        #papersTable_wrapper {{
            height: 100%;
        }}
        .paper-title {{ min-width: 250px; }}
        .section-summary {{ border-left: 3px solid #667eea; padding-left: 0.75rem; margin-bottom: 0.5rem; }}
        .section-heading {{ font-weight: 600; color: #333; }}
        .arxiv-link {{ color: #b31b1b; text-decoration: none; }}
        .arxiv-link:hover {{ text-decoration: underline; }}
        .direction-badge {{ font-size: 0.75rem; padding: 0.2rem 0.4rem; }}
        .direction-ref {{ background-color: #cfe2ff; color: #084298; }}
        .direction-cited {{ background-color: #f8d7da; color: #842029; }}
        .direction-both {{ background-color: #fff3cd; color: #664d03; }}
        .recommendation-reason {{ font-size: 0.8rem; color: #198754; font-style: italic; }}
        .gallery-thumb {{ width: 60px; height: 45px; object-fit: cover; cursor: pointer; border-radius: 4px; border: 1px solid #ddd; }}
        .gallery-thumb:hover {{ opacity: 0.8; border-color: #667eea; }}
        .gallery-modal-img {{ max-height: 90vh; width: auto; max-width: 95vw; }}
        .author-affiliations {{ font-size: 0.75rem; color: #6c757d; }}
        .root-affiliation {{ font-size: 0.8rem; color: #adb5bd; margin-left: 0.5rem; }}
        .filter-btn {{ font-size: 0.75rem; padding: 0.2rem 0.5rem; }}
        .filter-btn.active {{ box-shadow: 0 0 0 2px rgba(102, 126, 234, 0.5); }}
        
        /* Masonry gallery like Google Images */
        .masonry-gallery {{
            column-count: 4;
            column-gap: 12px;
            padding: 12px;
        }}
        @media (max-width: 1200px) {{ .masonry-gallery {{ column-count: 3; }} }}
        @media (max-width: 768px) {{ .masonry-gallery {{ column-count: 2; }} }}
        .masonry-item {{
            break-inside: avoid;
            margin-bottom: 12px;
            cursor: pointer;
            border-radius: 8px;
            overflow: hidden;
            background: #fff;
            box-shadow: 0 1px 3px rgba(0,0,0,0.1);
            transition: transform 0.2s, box-shadow 0.2s;
        }}
        .masonry-item:hover {{
            transform: translateY(-2px);
            box-shadow: 0 4px 12px rgba(0,0,0,0.15);
        }}
        .masonry-item img {{
            width: 100%;
            height: auto;
            display: block;
        }}
        .masonry-caption {{
            padding: 6px 8px;
            font-size: 0.75rem;
            color: #666;
            background: #fafafa;
            border-top: 1px solid #eee;
        }}
    </style>
</head>
<body>
    <nav class="navbar navbar-dark bg-dark py-2">
        <div class="container-fluid">
            <span class="navbar-brand mb-0 h1 fs-6">📚 {root_title[:50]}{'...' if len(root_title) > 50 else ''}{affil_html}</span>
            <span class="navbar-text text-light">
                <span class="badge bg-primary me-2">📖 {citation_stats['num_references']} references</span>
                <span class="badge bg-info">📝 {citation_stats['num_cited_by']} citing</span>{completeness_html}
            </span>
        </div>
    </nav>

    <div class="main-container">
        <!-- Left: Current Paper Analysis -->
        <div class="left-panel">
            {summary_html}
            {gallery_button_html}
        </div>
        
        <!-- Right: Related Papers -->
        <div class="right-panel">
            {table_html}
        </div>
    </div>

    {gallery_modal_html}

    <script src="https://cdn.jsdelivr.net/npm/bootstrap@5.3.0/dist/js/bootstrap.bundle.min.js"></script>
    <script src="https://code.jquery.com/jquery-3.7.0.min.js"></script>
    <script src="https://cdn.datatables.net/1.13.7/js/jquery.dataTables.min.js"></script>
    <script src="https://cdn.datatables.net/1.13.7/js/dataTables.bootstrap5.min.js"></script>
    <script>
        $(document).ready(function() {{
            var table = $('#papersTable').DataTable({{
                pageLength: 25,
                order: [[3, 'desc']],  // Sort by citations desc
                lengthMenu: [[10, 25, 50, -1], [10, 25, 50, "All"]],
                columnDefs: [
                    {{ orderable: false, targets: 0 }}
                ],
                language: {{
                    emptyTable: "No related papers found",
                    info: "Showing _START_ to _END_ of _TOTAL_ papers",
                    lengthMenu: "Show _MENU_ papers"
                }}
            }});
            
            // Filter by citation direction
            $('.filter-btn').click(function() {{
                var filter = $(this).data('filter');
                
                // Update button states
                $('.filter-btn').removeClass('active');
                $(this).addClass('active');
                
                // Apply filter
                if (filter === 'all') {{
                    table.column(0).search('').draw();
                }} else if (filter === 'ref') {{
                    table.column(0).search('📖 Ref').draw();
                }} else if (filter === 'cited') {{
                    table.column(0).search('📝 Cites').draw();
                }}
            }});
        }});
        
        function showImage(src, caption) {{
            document.getElementById('modalImage').src = src;
            document.getElementById('modalCaption').textContent = caption;
            var modal = new bootstrap.Modal(document.getElementById('imageModal'));
            modal.show();
        }}
        
        // Gallery carousel navigation
        var currentImageIndex = 0;
        var galleryImages = [];
        
        function initGallery(images) {{
            galleryImages = images;
        }}
        
        function showGalleryImage(index) {{
            if (galleryImages.length === 0) return;
            currentImageIndex = (index + galleryImages.length) % galleryImages.length;
            var img = galleryImages[currentImageIndex];
            document.getElementById('galleryMainImage').src = img.src;
            document.getElementById('galleryCaption').textContent = img.caption;
            document.getElementById('galleryCounter').textContent = (currentImageIndex + 1) + ' / ' + galleryImages.length;
        }}
        
        function nextImage() {{
            showGalleryImage(currentImageIndex + 1);
        }}
        
        function prevImage() {{
            showGalleryImage(currentImageIndex - 1);
        }}
    </script>
</body>
</html>
"""
        with open(output_file, 'w') as f:
            f.write(html)

        return os.path.abspath(output_file)

    def _build_summary_section(self, ai_summary: Optional[Dict]) -> str:
        """Build AI summary card with section summaries."""
        if not ai_summary:
            return """
            <div class="card mb-3">
                <div class="card-header bg-secondary text-white">
                    <strong>🤖 AI Analysis</strong>
                </div>
                <div class="card-body">
                    <p class="text-muted mb-0">AI summary not available. Set OPENAI_API_KEY to enable.</p>
                </div>
            </div>
            """

        # Main summary bullets
        summary_items = "".join(f"<li>{item}</li>" for item in ai_summary.get('summary', []))
        contrib_items = "".join(f"<li>{item}</li>" for item in ai_summary.get('contributions', []))
        
        score = ai_summary.get('relevance_score', '?')
        if isinstance(score, (list, dict)):
            score = str(score)

        # Section summaries with hierarchy
        section_html = ""
        section_summaries = ai_summary.get('section_summaries', [])
        if section_summaries:
            sections = ""
            for s in section_summaries:
                heading = s.get('heading', 'Section')
                summary = s.get('summary', '')
                level = s.get('level', 1)
                
                if level == 1:
                    sections += f"""
                <div class="section-summary">
                    <span class="section-heading">{heading}:</span>
                    <span class="small">{summary}</span>
                </div>
                """
                else:
                    sections += f"""
                <div class="section-summary" style="margin-left: 1rem; border-left-color: #a0aec0;">
                    <span class="section-heading text-muted">{heading}:</span>
                    <span class="small text-muted">{summary}</span>
                </div>
                """
            section_html = f"""
            <div class="mt-3">
                <h6>📑 Section Overview</h6>
                {sections}
            </div>
            """

        # Limitations
        limitations_html = ""
        limitations = ai_summary.get('limitations', [])
        if limitations:
            items = "".join(f"<li class='small'>{item}</li>" for item in limitations[:3])
            limitations_html = f"""
            <div class="mt-2">
                <h6>⚠️ Limitations</h6>
                <ul class="small text-muted mb-0">{items}</ul>
            </div>
            """

        return f"""
        <div class="card mb-3">
            <div class="card-header bg-primary text-white">
                <strong>🤖 AI Analysis</strong>
                <span class="badge bg-warning text-dark float-end">{score}/10</span>
            </div>
            <div class="card-body">
                <h6>Summary</h6>
                <ul class="small">{summary_items}</ul>
                
                <h6>Key Contributions</h6>
                <ul class="small">{contrib_items}</ul>
                
                {section_html}
                {limitations_html}
            </div>
        </div>
        """

    def _build_gallery_modal(self, artifacts: Optional[List[Dict]]) -> tuple:
        """Build gallery button and full-screen modal for figures/tables."""
        if not artifacts:
            return "", ""

        # Process images
        images_data = []
        for i, item in enumerate(artifacts):
            if isinstance(item, str):
                img_path = item
                caption = os.path.basename(item)
                img_type = 'figure' if 'figure' in img_path.lower() else 'table'
            else:
                img_path = item.get('path', '')
                caption = item.get('caption') or os.path.basename(img_path)
                img_type = item.get('type', 'figure')

            if not img_path or not os.path.exists(img_path):
                continue

            try:
                with open(img_path, "rb") as f:
                    encoded = base64.b64encode(f.read()).decode('utf-8')
                
                images_data.append({
                    'encoded': encoded,
                    'caption': caption,
                    'type': img_type,
                    'safe_caption': caption[:100].replace("'", "\\'").replace('"', '\\"').replace('\n', ' ')
                })
            except Exception:
                pass

        if not images_data:
            return "", ""

        # Build thumbnail strip (max 5)
        thumbs_html = ""
        for i, img in enumerate(images_data[:5]):
            thumbs_html += f"""
            <img src="data:image/png;base64,{img['encoded']}" 
                 class="gallery-thumb me-1" 
                 alt="{img['caption'][:30]}"
                 data-bs-toggle="modal" 
                 data-bs-target="#galleryModal"
                 onclick="showGalleryImage({i})">
            """

        # Build button section
        button_html = f"""
        <div class="card mb-3">
            <div class="card-header bg-white d-flex justify-content-between align-items-center">
                <strong>🖼️ Figures & Tables</strong>
                <button class="btn btn-sm btn-primary" type="button" data-bs-toggle="modal" data-bs-target="#galleryModal">
                    View All ({len(images_data)})
                </button>
            </div>
            <div class="card-body py-2">
                {thumbs_html}
                {f'<span class="text-muted small ms-1">+{len(images_data) - 5} more</span>' if len(images_data) > 5 else ''}
            </div>
        </div>
        """

        # Build masonry grid items
        masonry_html = ""
        for i, img in enumerate(images_data):
            type_icon = "📊" if img['type'] == 'table' else "📈"
            masonry_html += f"""
            <div class="masonry-item" onclick="showImage('data:image/png;base64,{img['encoded']}', '{img['safe_caption']}')">
                <img src="data:image/png;base64,{img['encoded']}" alt="{img['caption'][:50]}">
                <div class="masonry-caption">{type_icon} {img['caption'][:60]}{'...' if len(img['caption']) > 60 else ''}</div>
            </div>
            """

        # Build JS array for navigation
        js_images = ",".join([
            f"{{src: 'data:image/png;base64,{img['encoded']}', caption: '{img['safe_caption']}'}}"
            for img in images_data
        ])

        modal_html = f"""
        <!-- Gallery Modal with Masonry Layout -->
        <div class="modal fade" id="galleryModal" tabindex="-1">
            <div class="modal-dialog modal-fullscreen">
                <div class="modal-content">
                    <div class="modal-header py-2 bg-light">
                        <h5 class="modal-title">🖼️ Figures & Tables ({len(images_data)} items)</h5>
                        <button type="button" class="btn-close" data-bs-dismiss="modal"></button>
                    </div>
                    <div class="modal-body p-0" style="overflow-y: auto; background: #f0f0f0;">
                        <div class="masonry-gallery">
                            {masonry_html}
                        </div>
                    </div>
                </div>
            </div>
        </div>
        
        <!-- Single Image Modal -->
        <div class="modal fade" id="imageModal" tabindex="-1" data-bs-backdrop="true">
            <div class="modal-dialog modal-fullscreen">
                <div class="modal-content">
                    <div class="modal-header py-2 bg-dark">
                        <p id="modalCaption" class="mb-0 text-light small flex-grow-1"></p>
                        <button type="button" class="btn-close btn-close-white" data-bs-dismiss="modal"></button>
                    </div>
                    <div class="modal-body d-flex align-items-center justify-content-center bg-dark p-2">
                        <img id="modalImage" src="" class="gallery-modal-img">
                    </div>
                </div>
            </div>
        </div>
        
        <script>
            initGallery([{js_images}]);
        </script>
        """

        return button_html, modal_html

    def _build_papers_table(
        self, 
        papers: List[Dict], 
        recommended_ids: Set[str],
        ai_recommendations: Optional[List[Dict]] = None
    ) -> str:
        """Build papers table with citation direction and integrated recommendations."""
        
        # Build recommendation reasons map
        rec_reasons = {}
        if ai_recommendations:
            for r in ai_recommendations:
                if r.get('id') and r.get('ai_reason'):
                    rec_reasons[r['id']] = r['ai_reason']
        
        rows = ""
        for p in papers:
            pid = p['id']
            is_recommended = pid in recommended_ids
            row_class = 'recommended-row' if is_recommended else ''
            
            # Citation direction badge
            direction = p.get('citation_direction', 'references')
            if direction == 'references':
                dir_badge = '<span class="badge direction-badge direction-ref">📖 Ref</span>'
            elif direction == 'cited_by':
                dir_badge = '<span class="badge direction-badge direction-cited">📝 Cites</span>'
            else:
                dir_badge = '<span class="badge direction-badge direction-both">🔄 Both</span>'

            # Citation count
            cite_count = p.get('citation_count') or 0
            if cite_count >= 100:
                cite_html = f'<span class="citation-badge">{cite_count}</span>'
            else:
                cite_html = str(cite_count)

            # Title with link
            title = p.get('title') or 'Unknown'
            url = get_arxiv_url(p)
            
            if url:
                if 'arxiv.org' in url:
                    title_html = f'<a href="{url}" target="_blank" class="arxiv-link">{title}</a>'
                else:
                    title_html = f'<a href="{url}" target="_blank" class="text-decoration-none">{title}</a>'
            else:
                title_html = title

            # Recommendation badge and reason
            rec_html = ""
            if is_recommended:
                reason = rec_reasons.get(pid, '')
                rec_html = '<span class="badge bg-success ms-1">⭐</span>'
                if reason:
                    rec_html += f'<div class="recommendation-reason mt-1">💡 {reason}</div>'

            # Abstract preview
            abstract = p.get('abstract') or ''
            if abstract:
                abstract_preview = abstract[:150] + '...' if len(abstract) > 150 else abstract
                abstract_html = f'<small class="text-muted d-block mt-1">{abstract_preview}</small>'
            else:
                abstract_html = '<small class="text-muted d-block mt-1 fst-italic">No abstract</small>'

            # Author affiliations
            authors = p.get('authors') or []
            affil_html = ""
            if authors:
                # Collect unique affiliations
                affiliations = set()
                for author in authors[:5]:  # Limit to first 5 authors
                    for affil in (author.get('affiliations') or []):
                        if affil:
                            affiliations.add(affil)
                
                if affiliations:
                    affil_list = ', '.join(sorted(affiliations)[:3])  # Show max 3
                    if len(affiliations) > 3:
                        affil_list += f' +{len(affiliations) - 3} more'
                    affil_html = f'<div class="author-affiliations">🏛️ {affil_list}</div>'

            rows += f"""
            <tr class="{row_class}">
                <td>
                    {dir_badge}
                    {rec_html}
                </td>
                <td class="paper-title">
                    {title_html}
                    {affil_html}
                    {abstract_html}
                </td>
                <td>{p.get('year') or '—'}</td>
                <td>{cite_html}</td>
            </tr>
            """

        return f"""
        <div class="card table-card">
            <div class="card-header bg-white d-flex justify-content-between align-items-center py-2">
                <strong>📄 Related Papers ({len(papers)})</strong>
                <div class="btn-group" role="group">
                    <button type="button" class="btn btn-outline-secondary filter-btn active" data-filter="all">All</button>
                    <button type="button" class="btn btn-outline-primary filter-btn" data-filter="ref">📖 References</button>
                    <button type="button" class="btn btn-outline-danger filter-btn" data-filter="cited">📝 Cites</button>
                </div>
            </div>
            <div class="card-body">
                <table id="papersTable" class="table table-hover table-sm">
                    <thead class="table-light">
                        <tr>
                            <th style="width: 10%">Type</th>
                            <th style="width: 65%">Title & Abstract</th>
                            <th style="width: 10%">Year</th>
                            <th style="width: 15%">Cites</th>
                        </tr>
                    </thead>
                    <tbody>
                        {rows}
                    </tbody>
                </table>
            </div>
        </div>
        """

    def generate_markdown(self, output_file: str = "citation_summary.md") -> str:
        """Generates a Markdown report."""
        papers = self.db.get_all_papers()
        papers.sort(key=lambda x: -(x.get('citation_count') or 0))

        md_lines = ["# Citation Graph Summary", ""]
        md_lines.append(f"**Total Papers:** {len(papers)}")
        md_lines.append("")
        md_lines.append("| Title | Year | Cites |")
        md_lines.append("|---|---|---|")

        for p in papers:
            title = (p['title'] or "Unknown").replace("|", "-")
            url = get_arxiv_url(p) or '#'
            md_lines.append(f"| [{title}]({url}) | {p['year']} | {p['citation_count']} |")

        with open(output_file, 'w') as f:
            f.write("\n".join(md_lines))

        return os.path.abspath(output_file)

# Template `apra_phase1`

From **APRA (1)_merged (1).pdf** (the final APRA Phase-I report), 2026-12-07

## Detected from the document
- cover, certificate, declaration, acknowledgement, abstract pages (as vtu_phase1)
- page border on cover and front matter only; '2026-27' centred at the foot of front pages
- chapter pages: italic header (title | academic year) with 1.5 pt rule; footer (Dept. | page) with rule
- headings: 'CHAPTER n: TITLE' bold 16 pt, sections bold 14 pt, colour #0F4761, left aligned
- body: Times New Roman 12, justified, 1.5 spacing, 0.5 inch first-line indent
- captions: 'Figure n.m – text' bold italic below; 'Table n.m: text' bold above
- contents: borderless table Chapter No. | Description | Page No., sections listed
- chapter outline: 10 chapters with their sections (info.json 'outline')

## Notes
- built from a PDF (no .docx of the final report on disk): values measured with PyMuPDF
- List of Figures / List of Tables pages still use the dotted-leader list, not the PDF's tables

## Chapter outline
1. INTRODUCTION
   - Background Study
   - Problem Statement
   - Existing Systems
   - Proposed System
   - Aim of the Project
   - Objectives of the Project
   - Scope of the Project
   - Summary
2. LITERATURE SURVEY
   - Overview of Literature Review Methodology
   - Review of AI Research Assistant Tools
   - LLM-Based Agent Frameworks
   - RAG and Knowledge Retrieval Systems
   - Local LLM Deployment Techniques
   - Comparative Analysis Table
   - Research Gaps Identified
   - Summary
3. REQUIREMENT SPECIFICATION
   - Hardware Requirements
   - Software Requirements
   - Development Environment
   - Functional Requirements
   - Non-Functional Requirements
   - Use Case Identification
   - Summary
4. SYSTEM DESIGN
   - System Architecture Overview
   - High-Level Architecture Diagram Description
   - Agentic Pipeline Design
   - RAG Module Design
   - Hybrid Model Architecture (API + Ollama)
   - Data Flow Diagram
   - UML Diagrams
   - Database and Storage Design
   - API Design and Endpoint Specifications
   - Summary
5. AGENT DESIGN AND AI MODEL ARCHITECTURE
   - Agent Design Philosophy
   - Orchestrator Agent Design
   - Retrieval-Augmented Generation Pipeline
   - Large Language Model Integration
   - Knowledge Graph Agent Design
6. TECHNOLOGY STACK, ALGORITHMS, AND DESIGN PATTERNS
   - Technology Stack
   - Key Algorithms
   - Design Patterns Applied
   - Security and Privacy Design
7. SYSTEM DEPLOYMENT ARCHITECTURE AND RISK ANALYSIS
   - Deployment Architecture
   - Scalability Considerations
   - Risk Analysis
   - Ethical Considerations
8. USE CASE ANALYSIS AND USER INTERFACE DESIGN
   - Primary Use Cases
   - User Interface Design
   - Accessibility and Internationalisation
9. ADVANTAGES, LIMITATIONS, AND FUTURE ENHANCEMENTS
   - Advantages of the Proposed System
   - Limitations
   - Future Enhancements
10. CONCLUSION

# Company & Product Vision

## What We're Building

A **free, open-source AI coding assistant** that competes with Claude Code, Cursor, and GitHub Copilot by offering:
- Zero subscription fees (users bring their own API keys)
- Superior code intelligence via StreamRAG
- Full customization and control (open-source, self-hosted)

## Product Name

TBD - Working name: "DevAssist" / "CodeForge" / To be decided

## Product Definition

### What It Is
A **rebranded fork of Claude Code** with:
1. **NVIDIA + OpenRouter API integration** instead of Claude API
2. **StreamRAG bundled as a built-in skill** for production-grade code intelligence
3. **Free to use** - users provide their own API keys from NVIDIA or OpenRouter

### What It Is NOT
- NOT a plugin/skill for Claude Code (it IS Claude Code, rebranded)
- NOT a SaaS subscription service
- NOT an API service that others call
- NOT using Claude API (no Anthropic dependency)

## Technical Architecture

```
Rebranded Claude Code (Forked)
├── CLI Interface (from Claude Code - minimal changes)
├── LLM Provider Layer (NEW - replaces Anthropic API)
│   ├── NVIDIA API client
│   ├── OpenRouter API client
│   └── Provider selection & key management
└── StreamRAG (Built-in skill - production-grade)
    ├── Incremental code graph
    ├── Multi-language parsers
    └── Advanced queries & analysis
```

## Business Model

### Revenue Strategy
**Professional Services** (Open-source product drives leads)

Monetization through:
- **Consulting** - Custom implementations for enterprises
- **Training** - Workshops and certification programs
- **Custom Integrations** - Tailored solutions for specific workflows
- **Enterprise Implementation** - On-premise deployment, security hardening, compliance

### Why This Model Works
- Free product builds massive adoption
- StreamRAG's superior tech creates consulting demand
- Enterprise customers pay for implementation/support
- Similar to Red Hat, HashiCorp, GitLab early days

## Value Proposition

### Triple Advantage

1. **💰 Zero Cost**
   - No $20-30/month subscriptions
   - Just bring your NVIDIA or OpenRouter API key
   - Appeals to price-sensitive developers and companies

2. **🧠 Superior Code Intelligence**
   - StreamRAG provides better code understanding than competitors
   - Accurate dependency tracking
   - Incremental updates
   - Multi-language support
   - Advanced features: dead code detection, circular dependencies, refactoring impact

3. **⚙️ Full Control**
   - Open-source (can audit, modify, extend)
   - Self-hosted (data stays private)
   - Customizable for enterprise workflows
   - No vendor lock-in

### Competitive Positioning

| Feature | Our Product | Claude Code | Cursor | GitHub Copilot |
|---------|-------------|-------------|--------|----------------|
| Cost | Free (BYOK) | $20-30/mo | $20/mo | $10-20/mo |
| Code Intelligence | StreamRAG (best-in-class) | Basic | Good | Basic |
| Customization | Full (open-source) | Limited | Limited | None |
| Self-hosted | Yes | No | No | No |
| Multi-LLM | Yes (NVIDIA, OpenRouter) | No | Limited | No |

## Target Market

### Launch Phase (Year 1)
**Individual developers & small teams** who:
- Want powerful AI coding assistance
- Can't justify $20-30/month per developer
- Value privacy and control
- Are comfortable with technical setup

### Growth Phase (Year 2-3)
**Startups and SMBs (5-50 developers)** who:
- Need cost-effective AI tooling
- Want to avoid vendor lock-in
- Require customization for their stack
- Become consulting/training customers

### Enterprise Phase (Year 3+)
**Large organizations (100+ developers)** who:
- Need on-premise/private cloud deployment
- Require security compliance and audit trails
- Want custom integrations with their tools
- Pay for implementation and support services

## Product Scope

### MVP Launch (Minimal Feature Parity)
Match core Claude Code capabilities:
- ✅ Chat interface for AI assistance
- ✅ File editing and code generation
- ✅ Command execution (bash, git, etc.)
- ✅ NVIDIA + OpenRouter API integration
- ✅ Basic configuration and setup

### StreamRAG (Production-Grade from Day One)
Complete and polished code intelligence:

**Features:**
- ✅ Incremental file watching and updates
- ✅ Persistent graph storage
- ✅ Dead code detection
- ✅ Circular dependency analysis
- ✅ Refactoring impact analysis
- ✅ Multi-language support (Python, TypeScript, Rust, Java, etc.)
- ✅ Advanced queries (callers, callees, impact, dependencies)

**Reliability:**
- ✅ Handle 100k+ file codebases
- ✅ Memory optimized
- ✅ Parser daemon stability
- ✅ Edge case handling
- ✅ Comprehensive testing (5000+ tests)

**Developer Experience:**
- ✅ Clear error messages
- ✅ Progress indicators
- ✅ Configuration system
- ✅ Comprehensive documentation
- ✅ Debugging tools
- ✅ Plugin architecture for custom extractors

### Post-Launch Enhancements (Based on User Feedback)
Features to add after initial launch:
- Team collaboration features
- Web UI option
- Enhanced plugin ecosystem
- Additional LLM providers
- Performance profiling tools
- IDE integrations (VSCode, JetBrains)

## Launch Strategy

### Approach: StreamRAG-First

**Why?** For a professional services business, StreamRAG must be world-class from day one. Enterprise clients pay for proven, production-grade technology.

**Timeline: 7 Months**

#### Phase 1: Harden StreamRAG Core (Months 1-3)
- Large codebase performance (100k+ files)
- Memory optimization
- Parser daemon stability
- Comprehensive testing (5000+ tests)
- Error handling and recovery

#### Phase 2: Complete StreamRAG Features (Months 3-5)
- Incremental file watching
- Persistent graph storage
- Dead code detection
- Circular dependency analysis
- Refactoring impact analysis
- Advanced query capabilities

#### Phase 3: Developer Experience (Months 5-6)
- Configuration system
- Comprehensive documentation
- Progress indicators
- Debugging tools
- Plugin architecture

#### Phase 4: Fork & Integration (Month 7)
- Fork and rebrand Claude Code
- Implement NVIDIA + OpenRouter API layer
- Integrate production-grade StreamRAG
- Final testing and polish
- Launch!

### Go-to-Market

**Pre-Launch (Month 6-7)**
- Technical blog posts about StreamRAG's architecture
- Developer community engagement (Reddit, HN, Twitter)
- Demo videos showing capabilities
- Beta testing with early adopters

**Launch (Month 7)**
- GitHub release with comprehensive README
- Product Hunt launch
- Technical deep-dive blog post
- Free workshops/webinars to drive adoption

**Post-Launch (Month 8+)**
- Community building
- Consulting service offerings
- Case studies from early adopters
- Conference talks and presentations

## Success Metrics

### Product Adoption
- **Month 1:** 1,000 GitHub stars
- **Month 3:** 5,000 active users
- **Month 6:** 10,000 active users, 20+ community contributors

### Service Revenue
- **Month 6:** First consulting contract
- **Year 1:** 5 enterprise consulting engagements
- **Year 2:** $500k+ in professional services revenue

### Technical Excellence
- **Day 1:** 5000+ passing tests
- **Month 6:** Handle 100k+ file codebases with <1s query time
- **Year 1:** Recognized as best-in-class code intelligence by community

## Risks & Mitigations

### Technical Risks
- **Risk:** Claude Code updates break our fork
  - **Mitigation:** Minimal fork changes, maintain clean abstraction layers

- **Risk:** NVIDIA/OpenRouter APIs change or become paid
  - **Mitigation:** Multi-provider support, easy to add new providers

- **Risk:** StreamRAG performance issues at scale
  - **Mitigation:** Extensive performance testing, optimization focus in Phase 1

### Market Risks
- **Risk:** Low adoption due to technical setup complexity
  - **Mitigation:** Excellent docs, one-command install, video tutorials

- **Risk:** Competitors add similar features
  - **Mitigation:** Focus on StreamRAG superiority, continuous innovation

- **Risk:** Consulting revenue slower than expected
  - **Mitigation:** Freemium model option (free base + paid enterprise features)

## Brand & Positioning

### Brand Pillars
1. **Freedom** - Free as in cost AND free as in control
2. **Intelligence** - Best-in-class code understanding
3. **Transparency** - Open-source, no black boxes
4. **Community** - Built with and for developers

### Tagline Options
- "AI coding assistance, finally free"
- "Superior code intelligence, zero cost"
- "The open alternative to Claude Code and Cursor"
- "World-class AI coding, bring your own API key"

### Target Developer Persona
**Name:** Alex, Senior Full-Stack Developer

**Profile:**
- 5+ years experience
- Works at startup or small-medium company
- Values privacy and control
- Frustrated by subscription fatigue
- Willing to invest time in better tools
- Active in developer communities
- Advocates for open-source

**Pain Points:**
- Tired of paying $20-30/month for AI tools
- Wants better code understanding than current tools
- Needs to work with large, complex codebases
- Concerned about sending code to third-party APIs
- Wants to customize tools for their workflow

**Why They Choose Us:**
- Free saves them money
- StreamRAG handles their complex codebase better
- Open-source means they can audit and customize
- Self-hosted keeps their code private
- Active community provides support

## Next Steps

1. **Finalize branding** - Choose product name and visual identity
2. **Create detailed design doc** - Architecture, components, data flow
3. **Write implementation plan** - Task breakdown, timeline, milestones
4. **Begin Phase 1** - Harden StreamRAG core
5. **Set up infrastructure** - GitHub org, docs site, community channels

---

**Last Updated:** 2026-02-20
**Status:** Vision & Strategy Defined
**Next Milestone:** Design Document & Implementation Plan

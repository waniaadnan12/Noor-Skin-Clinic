"""Shared green clinic theme CSS for Noor Skin Clinic Streamlit pages."""

CUSTOM_CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Figtree:ital,wght@0,400;0,500;0,600;0,700;1,400&family=Fraunces:ital,opsz,wght@0,9..144,400;0,9..144,600;0,9..144,700;1,9..144,400&family=Material+Symbols+Rounded:opsz,wght,FILL,GRAD@20..48,100..700,0..1,-50..200&family=Material+Icons&display=swap');

/* Color tokens (deep green & cream clinic palette + soft semantic tints):
   Page Tint: #F4F8F6
   Porcelain: #F5F8F7
   Soft Mint Gradient: #EBF3EF
   White: #FFFFFF
   Pine (Deep Green): #14524F / #0E3C3A
   Apricot / Cream: #F2C6A8
   Ink: #1D2B2E
   Moss: #5C7471
   Rose: #9E2A2B / #FDF2F2
*/

html, body, .stApp, [data-testid="stAppViewContainer"] {
    color: #1D2B2E;
    background-color: #F4F8F6 !important;
    font-family: 'Figtree', system-ui, -apple-system, sans-serif;
}

.main, [data-testid="stMain"] {
    overflow-x: hidden;
}

/* Limit Figtree to real text elements only, excluding all icon fonts */
p, label, input, textarea, .stMarkdown, [data-testid="stMarkdownContainer"] p, [data-testid="stText"], td, th {
    font-family: 'Figtree', system-ui, -apple-system, sans-serif;
}

/* Explicit rule ensuring all Streamlit Material Icons / Symbols render as glyphs, never text */
[data-testid="stIconMaterial"],
span[data-testid="stIconMaterial"],
span[class*="material"],
span[class*="Material"],
.material-symbols-rounded,
.material-symbols-outlined,
.material-icons,
[data-testid="stExpander"] summary [data-testid="stIconMaterial"],
[data-testid="stExpander"] summary .material-symbols-rounded,
div[data-testid="stChatInputSubmitButton"] [data-testid="stIconMaterial"],
div[data-testid="stChatInputSubmitButton"] .material-symbols-rounded,
div[data-testid="stChatInput"] button [data-testid="stIconMaterial"] {
    font-family: "Material Symbols Rounded", "Material Icons", sans-serif !important;
    font-weight: normal !important;
    font-style: normal !important;
    line-height: 1 !important;
    letter-spacing: normal !important;
    text-transform: none !important;
    display: inline-block !important;
    white-space: nowrap !important;
    word-wrap: normal !important;
    direction: ltr !important;
    -webkit-font-smoothing: antialiased !important;
    text-rendering: optimizeLegibility !important;
    -moz-osx-font-smoothing: grayscale !important;
    font-feature-settings: 'liga' 1 !important;
    width: 1.25rem !important;
    height: 1.25rem !important;
    font-size: 1.25rem !important;
    vertical-align: middle !important;
    overflow: hidden !important;
}

/* Headings in Fraunces */
h1, h2, h3, .fraunces-title {
    font-family: 'Fraunces', Georgia, serif !important;
    color: #14524F !important;
    font-weight: 600 !important;
}

/* Main content spacing & width */
.block-container {
    max-width: 780px !important;
    padding-top: 3.75rem !important;
    padding-bottom: 3.5rem !important;
    padding-left: 1.25rem !important;
    padding-right: 1.25rem !important;
}

.admin-page-marker ~ * .block-container,
[data-testid="stMainBlockContainer"]:has(.admin-page-marker) {
    max-width: 1060px !important;
}

header[data-testid="stHeader"] {
    background-color: transparent !important;
    height: 3.25rem !important;
}

/* -------------------------------------------------------------------------- */
/* Sidebar Brand Block & Custom Navigation                                    */
/* -------------------------------------------------------------------------- */
[data-testid="stSidebar"] {
    background-color: #FFFFFF !important;
    border-right: 1px solid #DCE7E3 !important;
}

[data-testid="stSidebar"] [data-testid="stSidebarUserContent"] {
    padding-top: 1rem !important;
}

.sidebar-brand-block {
    background: linear-gradient(135deg, #F5F8F7 0%, #EBF3EF 100%);
    border: 1px solid rgba(20, 82, 79, 0.16);
    border-radius: 14px;
    padding: 0.85rem 0.95rem;
    margin-bottom: 0.85rem;
    display: flex;
    align-items: center;
    gap: 0.7rem;
    box-shadow: 0 1px 4px rgba(20, 82, 79, 0.05);
}
.sidebar-brand-icon {
    width: 38px;
    height: 38px;
    min-width: 38px;
    border-radius: 50%;
    background-color: #E6EFE9;
    border: 1px solid rgba(20, 82, 79, 0.22);
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 1.25rem;
}
.sidebar-brand-title {
    font-family: 'Fraunces', Georgia, serif;
    font-size: 1.15rem;
    font-weight: 600;
    color: #14524F;
    line-height: 1.2;
}
.sidebar-brand-sub {
    font-family: 'Figtree', sans-serif;
    font-size: 0.78rem;
    color: #5C7471;
    font-weight: 500;
    margin-top: 0.1rem;
}

/* Navigation links in sidebar (st.page_link & st.navigation fallback) */
.sidebar-nav-section {
    margin-bottom: 0.75rem;
}
.nav-link-wrap {
    margin-bottom: 0.3rem;
}
.nav-link-wrap a[data-testid="stPageLink-NavLink"],
[data-testid="stSidebarNavLink"] {
    display: flex !important;
    align-items: center !important;
    padding: 0.55rem 0.85rem !important;
    border-radius: 10px !important;
    font-size: 16px !important;
    font-weight: 600 !important;
    color: #1D2B2E !important;
    border: 1px solid transparent !important;
    text-decoration: none !important;
    cursor: pointer !important;
    transition: background-color 0.15s ease, border-color 0.15s ease !important;
}
.nav-link-wrap a[data-testid="stPageLink-NavLink"] p,
[data-testid="stSidebarNavLink"] span {
    font-size: 16px !important;
    font-weight: 600 !important;
}
.nav-link-wrap a[data-testid="stPageLink-NavLink"]:hover,
[data-testid="stSidebarNavLink"]:hover {
    background-color: #F2F7F4 !important;
    border-color: rgba(20, 82, 79, 0.18) !important;
    color: #14524F !important;
}
.nav-link-active a[data-testid="stPageLink-NavLink"],
[data-testid="stSidebarNavLink"][aria-current="page"] {
    background-color: #E4F0EA !important;
    border: 1px solid rgba(20, 82, 79, 0.28) !important;
    color: #14524F !important;
}
.nav-link-active a[data-testid="stPageLink-NavLink"] p {
    color: #14524F !important;
}
.sidebar-nav-divider {
    height: 1px;
    background-color: #E2EBE8;
    margin: 0.75rem 0 1rem 0;
}

/* -------------------------------------------------------------------------- */
/* Soft Header Cards (Chat & Admin)                                           */
/* -------------------------------------------------------------------------- */
div[data-testid="stVerticalBlockBorderWrapper"]:has(.clinic-header-marker),
div[data-testid="stVerticalBlock"]:has(> div [data-testid="stMarkdownContainer"] .clinic-header-marker) {
    background: linear-gradient(135deg, #F8FBFA 0%, #E9F2EE 100%) !important;
    border: 1px solid rgba(20, 82, 79, 0.18) !important;
    border-radius: 16px !important;
    padding: 1.25rem 1.4rem !important;
    margin-bottom: 1.35rem !important;
    box-shadow: 0 2px 10px rgba(20, 82, 79, 0.05) !important;
}

.clinic-header-marker {
    display: none;
}

.clinic-header-title {
    font-family: 'Fraunces', Georgia, serif;
    font-size: 2.1rem;
    color: #14524F;
    font-weight: 600;
    line-height: 1.22;
    margin: 0;
    overflow: visible;
}
.clinic-header-meta {
    display: flex;
    align-items: center;
    gap: 0.75rem;
    margin-top: 0.55rem;
    flex-wrap: wrap;
}
.clinic-header-sub {
    font-size: 0.94rem;
    color: #1D2B2E;
    font-weight: 500;
    line-height: 1.45;
}
.clinic-header-caption {
    font-size: 0.78rem;
    color: #5C7471;
    margin-top: 0.45rem;
    line-height: 1.4;
}

/* Status & Live Pills */
.clinic-status-badge {
    display: inline-flex;
    align-items: center;
    gap: 0.4rem;
    background-color: #FFFFFF;
    color: #14524F;
    border: 1px solid rgba(20, 82, 79, 0.25);
    border-radius: 9999px;
    padding: 0.26rem 0.72rem;
    font-size: 0.82rem;
    font-weight: 600;
    line-height: 1;
}
.admin-live-pill {
    display: inline-flex;
    align-items: center;
    gap: 0.35rem;
    background-color: #E4F0EA;
    color: #14524F;
    border: 1px solid rgba(20, 82, 79, 0.28);
    border-radius: 9999px;
    padding: 0.22rem 0.65rem;
    font-size: 0.78rem;
    font-weight: 700;
    letter-spacing: 0.02em;
}
.status-dot {
    width: 8px;
    height: 8px;
    border-radius: 50%;
    display: inline-block;
}
.status-dot-open {
    background-color: #1D8A66;
    box-shadow: 0 0 0 2px rgba(29, 138, 102, 0.2);
}
.status-dot-closed {
    background-color: #9E2A2B;
    box-shadow: 0 0 0 2px rgba(158, 42, 43, 0.2);
}

/* Top New Chat Button */
div.top-new-chat-wrapper button {
    background-color: #FFFFFF !important;
    border: 1.5px solid #14524F !important;
    color: #14524F !important;
    border-radius: 10px !important;
    font-weight: 600 !important;
    font-size: 0.88rem !important;
    padding: 0.42rem 0.9rem !important;
    box-shadow: 0 1px 2px rgba(20, 82, 79, 0.04) !important;
}
div.top-new-chat-wrapper button:hover {
    background-color: #E4F0EA !important;
    border-color: #0E3C3A !important;
    color: #0E3C3A !important;
}

/* Visible Keyboard Focus on ALL interactive elements */
button:focus-visible, a:focus-visible, input:focus-visible, textarea:focus-visible {
    outline: 2px solid #14524F !important;
    outline-offset: 2px !important;
}

/* -------------------------------------------------------------------------- */
/* Example Prompt Cards (2x2 Grid with Lift & Tint Hover)                     */
/* -------------------------------------------------------------------------- */
.example-box {
    margin-bottom: 0.75rem;
    margin-top: 0.5rem;
}
.example-invitation {
    font-size: 0.96rem;
    color: #5C7471;
    font-weight: 500;
    margin-bottom: 0.75rem;
}
.example-cards-grid div.stButton button {
    background-color: #FFFFFF !important;
    border: 1px solid rgba(20, 82, 79, 0.2) !important;
    color: #14524F !important;
    border-radius: 14px !important;
    padding: 0.95rem 1rem !important;
    min-height: 64px !important;
    font-size: 0.94rem !important;
    font-weight: 600 !important;
    text-align: left !important;
    justify-content: flex-start !important;
    box-shadow: 0 2px 6px rgba(20, 82, 79, 0.05) !important;
    transition: transform 0.16s ease, background-color 0.16s ease, border-color 0.16s ease, box-shadow 0.16s ease !important;
    margin-bottom: 0.35rem !important;
}
.example-cards-grid div.stButton button p {
    font-size: 0.94rem !important;
    font-weight: 600 !important;
    color: #14524F !important;
    margin: 0 !important;
}
.example-cards-grid div.stButton button:hover {
    transform: translateY(-2px) !important;
    background-color: #EBF3EF !important;
    border-color: #14524F !important;
    box-shadow: 0 5px 12px rgba(20, 82, 79, 0.11) !important;
}

/* -------------------------------------------------------------------------- */
/* Chat Bubbles                                                               */
/* -------------------------------------------------------------------------- */
[data-testid="stChatMessage"] {
    background-color: transparent !important;
    padding: 0.6rem 0 !important;
    gap: 0.65rem !important;
}

/* Agent leaf avatar */
[data-testid="stChatMessage"]:not(:has([data-testid="chatAvatarIcon-user"])):not(:has([data-testid="stChatMessageAvatarUser"])) [data-testid="stChatMessageAvatarCustom"],
[data-testid="stChatMessage"]:not(:has([data-testid="chatAvatarIcon-user"])):not(:has([data-testid="stChatMessageAvatarUser"])) [data-testid="stChatMessageAvatarAssistant"] {
    background-color: #E6EFE9 !important;
    border: 1px solid rgba(20, 82, 79, 0.24) !important;
    border-radius: 50% !important;
}

/* Patient messages: right-aligned deep green with white text */
[data-testid="stChatMessage"]:has([data-testid="chatAvatarIcon-user"]),
[data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarUser"]) {
    justify-content: flex-end !important;
    flex-direction: row-reverse !important;
}
[data-testid="stChatMessage"]:has([data-testid="chatAvatarIcon-user"]) [data-testid="stChatMessageContent"],
[data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarUser"]) [data-testid="stChatMessageContent"] {
    background-color: #14524F !important;
    color: #FFFFFF !important;
    border-radius: 16px 16px 4px 16px !important;
    padding: 0.85rem 1.15rem !important;
    max-width: 75% !important;
    box-shadow: 0 2px 6px rgba(20, 82, 79, 0.14) !important;
    margin-left: auto !important;
}
[data-testid="stChatMessage"]:has([data-testid="chatAvatarIcon-user"]) [data-testid="stChatMessageContent"] p,
[data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarUser"]) [data-testid="stChatMessageContent"] span,
[data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarUser"]) [data-testid="stChatMessageContent"] li,
[data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarUser"]) [data-testid="stChatMessageContent"] div {
    color: #FFFFFF !important;
}

/* Agent messages: left-aligned white card with soft shadow */
[data-testid="stChatMessage"]:not(:has([data-testid="chatAvatarIcon-user"])):not(:has([data-testid="stChatMessageAvatarUser"])) [data-testid="stChatMessageContent"] {
    background-color: #FFFFFF !important;
    color: #1D2B2E !important;
    border-radius: 16px 16px 16px 4px !important;
    border: 1px solid #DCE7E3 !important;
    padding: 0.95rem 1.2rem !important;
    max-width: 75% !important;
    box-shadow: 0 2px 8px rgba(20, 82, 79, 0.06) !important;
}

/* Quick-Reply Chips under Agent Reply */
.quick-chips-wrapper {
    margin-top: 0.6rem;
    margin-bottom: 1rem;
}
.quick-chips-label {
    font-size: 0.82rem;
    color: #5C7471;
    font-weight: 500;
    margin-bottom: 0.4rem;
}
.quick-chips-grid {
    display: flex;
    flex-wrap: wrap;
    gap: 0.45rem;
}
.quick-chips-grid div.stButton button {
    background-color: #FFFFFF !important;
    border: 1px solid #14524F !important;
    color: #14524F !important;
    border-radius: 9999px !important;
    padding: 0.35rem 0.85rem !important;
    font-size: 0.85rem !important;
    font-weight: 600 !important;
    box-shadow: 0 1px 2px rgba(20, 82, 79, 0.04) !important;
}
.quick-chips-grid div.stButton button:hover {
    background-color: #EBF3EF !important;
    border-color: #14524F !important;
    color: #14524F !important;
}

/* -------------------------------------------------------------------------- */
/* Appointment Slip Component                                                 */
/* -------------------------------------------------------------------------- */
.appointment-slip {
    background-color: #FFFFFF;
    border: 1px solid #DCE7E3;
    border-left: 4px solid #14524F;
    border-radius: 12px;
    padding: 1.2rem 1.35rem;
    margin: 1rem 0;
    box-shadow: 0 2px 8px rgba(20, 82, 79, 0.06);
    font-family: 'Figtree', sans-serif;
}
.appointment-slip-cancel {
    border-left: 4px solid #9E2A2B !important;
}
.slip-header {
    display: flex;
    justify-content: space-between;
    align-items: center;
    margin-bottom: 0.8rem;
}
.slip-title {
    font-family: 'Fraunces', Georgia, serif;
    font-size: 1.14rem;
    font-weight: 600;
    color: #14524F;
}
.slip-title-cancel {
    color: #9E2A2B !important;
}
.slip-tag {
    font-size: 0.75rem;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    font-weight: 600;
    padding: 0.2rem 0.55rem;
    border-radius: 4px;
    background-color: #F2C6A8;
    color: #14524F;
}
.slip-tag-cancel {
    background-color: #FDF2F2 !important;
    color: #9E2A2B !important;
    border: 1px solid #F5C2C7 !important;
}
.slip-grid {
    display: flex;
    flex-direction: column;
    gap: 0.45rem;
}
.slip-row {
    display: flex;
    justify-content: space-between;
    font-size: 0.92rem;
    line-height: 1.4;
}
.slip-row-block {
    display: flex;
    flex-direction: column;
    gap: 0.2rem;
    padding: 0.25rem 0;
}
.slip-label {
    color: #5C7471;
    font-weight: 500;
}
.slip-value {
    color: #1D2B2E;
    font-weight: 600;
    text-align: right;
}
.slip-value-left {
    color: #1D2B2E;
    font-weight: 600;
    text-align: left;
}
.slip-divider {
    border-top: 1px dotted rgba(20, 82, 79, 0.35);
    margin: 0.4rem 0;
}
.slip-fee {
    font-size: 0.95rem;
}

/* -------------------------------------------------------------------------- */
/* Chat Input Refinement                                                      */
/* -------------------------------------------------------------------------- */
div[data-testid="stChatInput"] {
    background-color: #FFFFFF !important;
    border: 1.5px solid rgba(20, 82, 79, 0.3) !important;
    border-radius: 28px !important;
    box-shadow: 0 2px 8px rgba(20, 82, 79, 0.06) !important;
    padding: 0.35rem 0.55rem !important;
}
div[data-testid="stChatInput"]:focus-within {
    border-color: #14524F !important;
    box-shadow: 0 0 0 3px rgba(20, 82, 79, 0.16) !important;
}
div[data-testid="stChatInput"] textarea {
    background-color: transparent !important;
    border: none !important;
    box-shadow: none !important;
    color: #1D2B2E !important;
    font-size: 0.96rem !important;
    font-family: 'Figtree', sans-serif !important;
    padding-top: 0.45rem !important;
    padding-bottom: 0.45rem !important;
}
div[data-testid="stChatInput"] button {
    border-radius: 50% !important;
    color: #FFFFFF !important;
    background-color: #14524F !important;
    border: none !important;
}
div[data-testid="stChatInput"] button:hover {
    background-color: #0E3C3A !important;
}

/* -------------------------------------------------------------------------- */
/* Compact Doctor Cards in Sidebar                                            */
/* -------------------------------------------------------------------------- */
.doc-card {
    background-color: #FFFFFF;
    border: 1px solid rgba(20, 82, 79, 0.22);
    border-radius: 12px 12px 0 0;
    padding: 0.7rem 0.85rem;
    display: flex;
    align-items: center;
    gap: 0.85rem;
    box-shadow: 0 1px 3px rgba(20, 82, 79, 0.04);
    font-family: 'Figtree', sans-serif;
}
.doc-card-avatar-img {
    width: 48px;
    height: 48px;
    min-width: 48px;
    min-height: 48px;
    border-radius: 50%;
    object-fit: cover;
    flex-shrink: 0;
}
.doc-card-avatar-initials {
    width: 48px;
    height: 48px;
    min-width: 48px;
    min-height: 48px;
    border-radius: 50%;
    display: flex;
    align-items: center;
    justify-content: center;
    font-family: 'Fraunces', Georgia, serif;
    font-size: 1.05rem;
    font-weight: 600;
    flex-shrink: 0;
}
.doc-card-info {
    display: flex;
    flex-direction: column;
    gap: 0.16rem;
    min-width: 0;
}
.doc-card-name {
    font-family: 'Fraunces', Georgia, serif;
    font-size: 0.98rem;
    font-weight: 600;
    color: #14524F;
    line-height: 1.25;
    margin: 0;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
}
.doc-card-specialty {
    font-size: 0.79rem;
    color: #5C7471;
    font-weight: 500;
    line-height: 1.2;
}
.doc-card-timing-fee {
    font-size: 0.75rem;
    color: #5C7471;
    line-height: 1.2;
}
.doc-slots-pill {
    display: inline-block;
    width: fit-content;
    font-size: 0.74rem;
    font-weight: 600;
    padding: 0.14rem 0.52rem;
    border-radius: 9999px;
    margin-top: 0.18rem;
    line-height: 1.25;
}
.doc-slots-pill-green {
    background-color: #E4F0EA;
    color: #14524F;
    border: 1px solid rgba(20, 82, 79, 0.22);
}
.doc-slots-pill-amber {
    background-color: #FEF3C7;
    color: #92400E;
    border: 1px solid rgba(217, 119, 6, 0.3);
}
.doc-slots-pill-grey {
    background-color: #EEF2F1;
    color: #5C7471;
    border: 1px solid rgba(92, 116, 113, 0.25);
}

/* Sidebar Doctor Book Button attached to card */
div.doc-card-button-wrapper {
    margin-bottom: 0.85rem;
}
div.doc-card-button-wrapper button {
    width: 100% !important;
    border-top-left-radius: 0 !important;
    border-top-right-radius: 0 !important;
    border-bottom-left-radius: 12px !important;
    border-bottom-right-radius: 12px !important;
    border: 1px solid rgba(20, 82, 79, 0.22) !important;
    border-top: none !important;
    background-color: #F7FAF8 !important;
    color: #14524F !important;
    font-size: 0.83rem !important;
    font-weight: 600 !important;
    padding: 0.32rem 0.6rem !important;
    transition: background-color 0.15s ease !important;
}
div.doc-card-button-wrapper button:hover {
    background-color: #E4F0EA !important;
    color: #0E3C3A !important;
}

/* Session Reference Card in Sidebar */
.session-ref-card {
    background-color: #F5F8F7;
    border: 1px solid rgba(20, 82, 79, 0.2);
    border-radius: 12px;
    padding: 0.65rem 0.85rem;
    margin-top: 0.9rem;
    font-family: 'Figtree', sans-serif;
}
.session-ref-label {
    font-size: 0.76rem;
    color: #5C7471;
    font-weight: 500;
}
.session-ref-code {
    font-family: 'Fraunces', Georgia, serif;
    font-size: 1.05rem;
    font-weight: 600;
    color: #14524F;
    margin: 0.1rem 0;
}
.session-ref-note {
    font-size: 0.75rem;
    color: #5C7471;
    line-height: 1.3;
}

/* -------------------------------------------------------------------------- */
/* Status / Thinking Box & Expander Theme                                     */
/* -------------------------------------------------------------------------- */
[data-testid="stExpander"] {
    background-color: #FFFFFF !important;
    border: 1px solid rgba(20, 82, 79, 0.22) !important;
    border-radius: 12px !important;
    box-shadow: 0 1px 4px rgba(20, 82, 79, 0.04) !important;
    overflow: hidden !important;
}
[data-testid="stExpander"] details {
    border: none !important;
    background-color: #FFFFFF !important;
}
[data-testid="stExpander"] summary {
    font-family: 'Figtree', system-ui, -apple-system, sans-serif !important;
    color: #14524F !important;
    font-weight: 600 !important;
    font-size: 0.92rem !important;
    background-color: #F5F8F7 !important;
    padding: 0.55rem 0.9rem !important;
}
[data-testid="stExpander"] summary:hover {
    background-color: #E4F0EA !important;
    color: #14524F !important;
}
[data-testid="stExpander"] summary svg,
[data-testid="stExpander"] summary [data-testid="stIconMaterial"] {
    color: #14524F !important;
}
[data-testid="stExpanderDetails"] {
    background-color: #FFFFFF !important;
    color: #1D2B2E !important;
    font-family: 'Figtree', system-ui, -apple-system, sans-serif !important;
    padding: 0.65rem 0.95rem !important;
}
[data-testid="stExpanderDetails"] p {
    font-family: 'Figtree', system-ui, -apple-system, sans-serif !important;
    color: #1D2B2E !important;
    font-size: 0.88rem !important;
    line-height: 1.45 !important;
    margin-bottom: 0.3rem !important;
}

/* Amber Warning Box */
.amber-warning-box {
    background-color: #FEF3C7;
    color: #92400E;
    border: 1px solid #F59E0B;
    border-radius: 10px;
    padding: 0.8rem 1rem;
    margin: 0.85rem 0;
    font-size: 0.92rem;
    font-weight: 500;
}

/* -------------------------------------------------------------------------- */
/* Admin Page: Stat Cards, Tabs, Zebra Tables, Empty States                   */
/* -------------------------------------------------------------------------- */
.admin-stat-card {
    background-color: #FFFFFF;
    border: 1px solid rgba(20, 82, 79, 0.16);
    border-top: 3px solid #14524F;
    border-radius: 14px;
    padding: 0.9rem 1rem;
    margin-bottom: 0.85rem;
    box-shadow: 0 2px 6px rgba(20, 82, 79, 0.05);
}
.admin-stat-green { border-top-color: #14524F; }
.admin-stat-amber { border-top-color: #D97706; }
.admin-stat-red   { border-top-color: #9E2A2B; }
.admin-stat-blue  { border-top-color: #2563EB; }
.admin-stat-grey  { border-top-color: #6B7280; }

.admin-stat-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 0.4rem;
}
.admin-stat-icon {
    font-size: 1.05rem;
    line-height: 1;
}
.admin-stat-label {
    font-size: 0.8rem;
    color: #5C7471;
    font-weight: 500;
    line-height: 1.25;
}
.admin-stat-value {
    font-family: 'Fraunces', Georgia, serif;
    font-size: 2rem;
    font-weight: 600;
    color: #14524F;
    margin-top: 0.3rem;
    line-height: 1.15;
}

/* Tabs */
[data-testid="stTabs"] [role="tablist"] {
    gap: 0.4rem;
    border-bottom: 1px solid #DCE7E3;
    margin-top: 0.65rem;
    margin-bottom: 1.1rem;
}
[data-testid="stTabs"] button[role="tab"] {
    font-size: 15px !important;
    font-weight: 600 !important;
    color: #5C7471 !important;
    padding: 0.55rem 0.9rem !important;
    background-color: transparent !important;
    border-bottom: 2px solid transparent !important;
}
[data-testid="stTabs"] button[role="tab"] p {
    font-size: 15px !important;
    font-weight: 600 !important;
}
[data-testid="stTabs"] button[role="tab"][aria-selected="true"] {
    color: #14524F !important;
    border-bottom: 3px solid #14524F !important;
}
[data-testid="stTabs"] [data-baseweb="tab-highlight"] {
    background-color: #14524F !important;
}

/* Admin cards & badges */
.admin-card {
    background-color: #FFFFFF;
    border: 1px solid rgba(20, 82, 79, 0.18);
    border-left: 4px solid #14524F;
    border-radius: 12px;
    padding: 0.9rem 1.05rem;
    margin-bottom: 0.75rem;
    box-shadow: 0 1px 4px rgba(20, 82, 79, 0.04);
}
.admin-card-urgent {
    background-color: #FDF2F2;
    border: 1px solid #F5C2C7;
    border-left: 4px solid #9E2A2B;
}
.admin-badge-new {
    display: inline-block;
    background-color: #F2C6A8;
    color: #14524F;
    font-size: 0.72rem;
    font-weight: 700;
    padding: 0.14rem 0.5rem;
    border-radius: 9999px;
    text-transform: uppercase;
    letter-spacing: 0.03em;
}
.admin-badge-urgent {
    display: inline-block;
    background-color: #9E2A2B;
    color: #FFFFFF;
    font-size: 0.72rem;
    font-weight: 700;
    padding: 0.14rem 0.5rem;
    border-radius: 9999px;
    text-transform: uppercase;
    letter-spacing: 0.03em;
}
.admin-badge-kind {
    display: inline-block;
    background-color: #E4F0EA;
    color: #14524F;
    font-size: 0.72rem;
    font-weight: 600;
    padding: 0.14rem 0.5rem;
    border-radius: 9999px;
    text-transform: uppercase;
    letter-spacing: 0.03em;
}

/* Admin Zebra Table */
.clinic-table-wrap {
    width: 100%;
    overflow-x: auto;
    border: 1px solid #DCE7E3;
    border-radius: 12px;
    background-color: #FFFFFF;
    box-shadow: 0 1px 4px rgba(20, 82, 79, 0.04);
    margin: 0.75rem 0 1rem 0;
}
.clinic-table {
    width: 100%;
    border-collapse: collapse;
    font-size: 0.9rem;
    text-align: left;
}
.clinic-table thead tr {
    background-color: #EBF3EF;
    color: #14524F;
    border-bottom: 1px solid #DCE7E3;
}
.clinic-table th {
    padding: 0.7rem 0.9rem;
    font-weight: 600;
    color: #14524F;
    white-space: nowrap;
}
.clinic-table td {
    padding: 0.68rem 0.9rem;
    color: #1D2B2E;
    border-bottom: 1px solid #EDF3F1;
}
.clinic-table tbody tr:nth-child(even) {
    background-color: #F7FAF8;
}
.clinic-table tbody tr:last-child td {
    border-bottom: none;
}
.status-pill-booked {
    display: inline-block;
    background-color: #E4F0EA;
    color: #14524F;
    border: 1px solid rgba(20, 82, 79, 0.25);
    font-size: 0.76rem;
    font-weight: 600;
    padding: 0.15rem 0.55rem;
    border-radius: 9999px;
    text-transform: capitalize;
}
.status-pill-cancelled {
    display: inline-block;
    background-color: #FDF2F2;
    color: #9E2A2B;
    border: 1px solid #F5C2C7;
    font-size: 0.76rem;
    font-weight: 600;
    padding: 0.15rem 0.55rem;
    border-radius: 9999px;
    text-transform: capitalize;
}

/* Friendly Empty State Card */
.clinic-empty-card {
    background-color: #FFFFFF;
    border: 1.5px dashed rgba(20, 82, 79, 0.28);
    border-radius: 14px;
    padding: 2rem 1.25rem;
    text-align: center;
    margin: 0.85rem 0;
}
.clinic-empty-icon {
    font-size: 2rem;
    line-height: 1.2;
    margin-bottom: 0.4rem;
}
.clinic-empty-title {
    font-family: 'Fraunces', Georgia, serif;
    font-size: 1.05rem;
    font-weight: 600;
    color: #14524F;
    margin-bottom: 0.2rem;
}
.clinic-empty-sub {
    font-size: 0.88rem;
    color: #5C7471;
}

/* Disable distracting Streamlit layout animations, keep spinner & card hover lift */
[data-testid="stSpinner"] > div, .stSpinner > div,
[data-testid="stExpander"] summary [data-testid="stSpinner"] > div {
    animation: rotate 0.75s linear infinite !important;
}

/* -------------------------------------------------------------------------- */
/* Mobile Responsive Adjustments (~390px)                                     */
/* -------------------------------------------------------------------------- */
@media (max-width: 540px) {
    .block-container {
        padding-top: 3.5rem !important;
        padding-left: 0.75rem !important;
        padding-right: 0.75rem !important;
    }
    .clinic-header-title {
        font-size: 1.65rem;
    }
    [data-testid="stChatMessage"]:has([data-testid="chatAvatarIcon-user"]) [data-testid="stChatMessageContent"],
    [data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarUser"]) [data-testid="stChatMessageContent"],
    [data-testid="stChatMessage"]:not(:has([data-testid="chatAvatarIcon-user"])):not(:has([data-testid="stChatMessageAvatarUser"])) [data-testid="stChatMessageContent"] {
        max-width: 88% !important;
    }
    div.stButton button {
        width: 100% !important;
    }
    .appointment-slip {
        padding: 1rem 0.9rem;
    }
    .slip-row {
        flex-direction: column;
        gap: 0.15rem;
    }
    .slip-value {
        text-align: left;
    }
    .admin-stat-value {
        font-size: 1.65rem;
    }
}
</style>
"""

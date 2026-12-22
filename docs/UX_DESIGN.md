# Product UX contract

The app must behave as a teaching product, not a debug collection of forms.

- Teacher: one authenticated workspace, persistent sidebar, one page per domain (overview, knowledge, materials, course editor, teacher review queue, analytics, family management). Reviewer and guardian use independent credentials and are not implicitly teacher-authorized.
- Course editor: left outline/course metadata, center selected-step or rehearsal preview, right inspector only for selected step. Put save/recover and generate preview in the top action bar. Put reversible add/reorder controls near the outline; collapse advanced branches/feedback rather than listing every step's fields at once.
- Knowledge: separate library, taxonomy and AI authoring tabs. Keep selected citations when switching; explicit source-to-candidate action. Authoring first sets goal/scope, then teaching preferences, then result review/handoff.
- Guardian: choose a learner → choose and start a course → review actual evidence and due reviews. Media permissions and deletion remain explicit in settings rather than beside the main child action.
- Classroom: child-facing single instruction, large answer controls, teacher/instruction display and clear evidence status. Show no invented progress, correct answer, or mastery. Audio/camera permission, fallback and cancellation remain explicit.
- Reviews: ordered lesson and rehearsal summary, decision then test/gray/formal stage; show locked prerequisites. Materials: upload, filter, preview, approve, archive; immutable published versions remain accessible.
- Visual language: neutral canvas, white surfaces, dark teal navigation, one primary teal action; system fonts; restrained radius and border. Desktop dense enough for work, mobile stacks rather than horizontally scrolls. Never hide required controls for the sake of styling.
- Acceptance: 1440px desktop actual three columns, 390px child/guardian no horizontal overflow, authentic sign-in reused across teacher routes; all existing functional and privacy checks remain in force. Use synthetic data and a separate local test database for browser QA.

The local project stays on E: and no company resources or public deployment are used.

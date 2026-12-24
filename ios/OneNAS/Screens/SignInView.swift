import SwiftUI

/// Password, a name when the NAS has more than one account, and the two-step code when it asks.
/// The web app's sign-in card, field for field and in its words.
struct SignInView: View {
    @Environment(Session.self) private var session
    @State private var name = ""
    @State private var password = ""
    @State private var code = ""
    @State private var wantsCode = false
    @State private var busy = false
    @State private var problem: String?
    @FocusState private var focus: Field?

    enum Field { case name, password, code }

    private var asksName: Bool { session.auth?.accounts == true }

    var body: some View {
        Door(line: "Sign in to \(session.host)") {
            VStack(alignment: .leading, spacing: 16) {
                if asksName {
                    DoorField(label: "Name (leave empty if you're the owner)", focused: focus == .name, focus: { focus = .name }) {
                        TextField("", text: $name)
                            .textContentType(.username)
                            .textInputAutocapitalization(.never)
                            .autocorrectionDisabled()
                            .focused($focus, equals: .name)
                            .submitLabel(.next)
                            .onSubmit { focus = .password }
                            .accessibilityIdentifier("name")
                    }
                }
                DoorField(label: "Password", focused: focus == .password, focus: { focus = .password }) {
                    SecureField("", text: $password)
                        .textContentType(.password)
                        .focused($focus, equals: .password)
                        .submitLabel(.go)
                        .onSubmit { Task { await go() } }
                        .accessibilityIdentifier("password")
                }
                if wantsCode {
                    DoorField(label: "Code from your authenticator app",
                              hint: "Lost your phone? Type one of your recovery codes instead.",
                              focused: focus == .code, focus: { focus = .code }) {
                        TextField("123456", text: $code)
                            .textContentType(.oneTimeCode)
                            .textInputAutocapitalization(.never)
                            .autocorrectionDisabled()
                            .monospacedDigit()
                            .focused($focus, equals: .code)
                            .submitLabel(.go)
                            .onSubmit { Task { await go() } }
                            .accessibilityIdentifier("code")
                            // go() sends typing here as it asks for the field, which can be a moment
                            // before there is one. Asked again once the field is really there.
                            .onAppear { focus = .code }
                    }
                }

                if session.warnsAboutHTTP {
                    DoorNote(icon: "lock.open.trianglebadge.exclamationmark",
                             text: "This address isn't on your home network and doesn't use https, so your password could be read on the way. Tailscale or https keeps it private.",
                             standing: true)
                }
                if let words = problem ?? session.notice {
                    // What went wrong is trouble; why the app is back at this screen is only news.
                    DoorNote(icon: problem == nil ? "info.circle" : "exclamationmark.triangle.fill", text: words, warns: problem != nil)
                        .accessibilityIdentifier("problem")
                }

                // The password was right and only the code is being asked: the web says "Verify" then.
                DoorButton(title: wantsCode ? "Verify" : "Sign in", busy: busy) { Task { await go() } }
                    .disabled(busy || password.isEmpty || (wantsCode && code.isEmpty))
                    .accessibilityIdentifier("signin")
            }
            .card(padding: 20)

            Button("Use a different address") { session.changeServer() }
                .buttonStyle(.doorLink)
        }
        // A field or a note that comes or goes changes the card's height: the page makes room for it.
        .animation(.snappy(duration: 0.25), value: asksName)
        .animation(.snappy(duration: 0.25), value: wantsCode)
        .animation(.snappy(duration: 0.25), value: problem ?? session.notice)
        .onAppear { focus = asksName ? .name : .password }
        .task {
            // The app may have last asked before it was signed in, or never: a NAS with several
            // accounts needs the name field, and it only says so here.
            let had = session.auth?.accounts == true
            await session.refreshAuth()
            if !had, session.auth?.accounts == true, name.isEmpty, password.isEmpty { focus = .name }
        }
    }

    private func go() async {
        guard !busy, !password.isEmpty else { return }
        busy = true
        problem = nil
        defer { busy = false }
        do {
            try await session.signIn(password: password, name: name.trimmingCharacters(in: .whitespaces), code: wantsCode ? code.trimmingCharacters(in: .whitespaces) : nil)
        } catch APIError.needsCode(let words) {
            if wantsCode { problem = words }        // the first time it's only asking
            wantsCode = true
            code = ""
            focus = .code
        } catch {
            problem = error.localizedDescription
            if case APIError.wrongPassword = error { password = "" }
        }
    }
}

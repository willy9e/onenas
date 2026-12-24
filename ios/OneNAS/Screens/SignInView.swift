import SwiftUI

/// The NAS's door. A OneNAS that has no password yet wants one made before anything else, and who
/// forgot theirs makes a new one; for everybody else there's the sign-in card.
struct SignInView: View {
    @Environment(Session.self) private var session
    @State private var forgot = false

    var body: some View {
        if session.auth?.needsPassword == true {
            FirstPasswordDoor()
        } else if forgot {
            ForgotPasswordDoor { forgot = false }
        } else {
            SignInDoor { forgot = true }
        }
    }
}

/// Password, a name when the NAS has more than one account, and the two-step code when it asks.
/// The web app's sign-in card, field for field and in its words.
private struct SignInDoor: View {
    @Environment(Session.self) private var session
    var forgot: () -> Void
    @State private var name = ""
    @State private var password = ""
    @State private var code = ""
    @State private var wantsCode = false
    @State private var busy = false
    @State private var problem: String?
    /// The NAS was asked whether it has several accounts, and didn't answer.
    @State private var unsure = false
    @FocusState private var focus: Field?

    enum Field { case name, password, code }

    /// Also while there's no telling: the password of anyone but the owner is a wrong one without
    /// the name it goes with, and a few of those lock this iPhone out for a while.
    private var asksName: Bool { session.auth.map { $0.accounts == true } ?? unsure }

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
                // Once it was right it makes way for the code, as on the web
                if !wantsCode {
                    DoorField(label: "Password", focused: focus == .password, focus: { focus = .password }) {
                        SecureField("", text: $password)
                            .textContentType(.password)
                            .focused($focus, equals: .password)
                            .submitLabel(.go)
                            .onSubmit { Task { await go() } }
                            .accessibilityIdentifier("password")
                    }
                } else {
                    DoorField(label: "Code from your authenticator app",
                              hint: "Lost your phone? Type one of your recovery codes instead.",
                              focused: focus == .code, focus: { focus = .code }) {
                        TextField("Code", text: $code, prompt: .standIn("123456"))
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

                if session.warnsAboutHTTP { InTheClearNote() }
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

            VStack(spacing: 0) {
                // The code is only asked for once the password was right
                if !wantsCode { Button("Forgot password?", action: forgot).accessibilityIdentifier("forgot") }
                Button("Use a different address") { session.changeServer() }
            }
            .buttonStyle(.doorLink)
        }
        // A field or a note that comes or goes changes the card's height: the page makes room for it.
        .animation(.snappy(duration: 0.25), value: asksName)
        .animation(.snappy(duration: 0.25), value: wantsCode)
        .animation(.snappy(duration: 0.25), value: problem ?? session.notice)
        .onAppear { focus = asksName ? .name : .password }
        .task {
            // The app may have last asked before it was signed in, or never: a NAS with several
            // accounts needs the name field, and it only says so here. One that doesn't answer is
            // asked until it does.
            let had = asksName
            while !(await session.refreshAuth()) {
                if Task.isCancelled { return }
                unsure = true
                try? await Task.sleep(for: .seconds(5))
            }
            if !had, asksName, name.isEmpty, password.isEmpty { focus = .name }
            // One account after all: the name field goes, and the keyboard needn't go with it
            if !asksName, focus == .name { focus = .password }
        }
    }

    private func go() async {
        guard !busy, !password.isEmpty else { return }
        busy = true
        problem = nil
        defer { busy = false }
        do {
            try await session.signIn(password: password, name: asksName ? name.trimmingCharacters(in: .whitespaces) : nil,
                                     code: wantsCode ? code.trimmingCharacters(in: .whitespaces) : nil)
        } catch APIError.needsCode(let words) {
            if wantsCode { problem = words }        // the first time it's only asking
            wantsCode = true
            code = ""
            focus = .code
        } catch APIError.wrongPassword(let words) {
            problem = words
            password = ""
            // It isn't right any more (changed since, in a browser): back from the code to it
            if wantsCode {
                wantsCode = false
                focus = .password
            }
            // It may be right for an account made since the NAS was last asked: then there's a name to type
            Task { await session.refreshAuth() }
        } catch {
            problem = error.localizedDescription
        }
    }
}

/// Before a password is typed for an address where it could be read on the way.
struct InTheClearNote: View {
    var body: some View {
        DoorNote(icon: "lock.open.trianglebadge.exclamationmark",
                 text: "This address isn't on your home network and doesn't use https, so your password could be read on the way. Tailscale or https keeps it private.",
                 standing: true)
    }
}

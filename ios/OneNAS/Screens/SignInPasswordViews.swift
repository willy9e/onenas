import SwiftUI

// The two passwords made at the door, before anybody is signed in: the first one of a new OneNAS,
// and a new one for an owner who forgot theirs. Field for field and in the words of the web app's
// sign-in page.

/// What's typed at these doors.
private enum PasswordField { case code, second, new, again }

/// A OneNAS nobody has a password for yet: it wants one before it lets anyone in.
struct FirstPasswordDoor: View {
    @Environment(Session.self) private var session
    @State private var password = ""
    @State private var again = ""
    @State private var busy = false
    @State private var problem: String?
    @FocusState private var focus: PasswordField?

    var body: some View {
        Door(line: "Create your password for \(session.host)") {
            VStack(alignment: .leading, spacing: 16) {
                Text("OneNAS can open every file in its folder, so it always needs a password. Use at least 12 characters: a few unrelated words make a strong one that's easy to remember.")
                    .font(.footnote).foregroundStyle(Theme.muted)
                    .fixedSize(horizontal: false, vertical: true)
                NewPasswordFields(password: $password, again: $again, focus: $focus) { create() }
                if session.warnsAboutHTTP { InTheClearNote() }
                if let problem {
                    DoorNote(icon: "exclamationmark.triangle.fill", text: problem).accessibilityIdentifier("problem")
                }
                DoorButton(title: "Create password", busy: busy, action: create)
                    .disabled(busy || password.isEmpty || again.isEmpty)
                    .accessibilityIdentifier("createPassword")
            }
            .card(padding: 20)

            Button("Use a different address") { session.changeServer() }
                .buttonStyle(.doorLink)
        }
        .animation(.snappy(duration: 0.25), value: problem)
        .onAppear { focus = .new }
        .task {
            // A NAS that's only starting hasn't read its settings yet, and says it has no password. It
            // knows better in a moment, and then the sign-in card is the one to show.
            while !Task.isCancelled {
                try? await Task.sleep(for: .seconds(5))
                if !Task.isCancelled, !busy { await session.refreshAuth() }
            }
        }
    }

    private func create() {
        guard !busy else { return }
        problem = NewPassword.trouble(password, again: again)
        guard problem == nil else { return }
        busy = true
        Task {
            defer { busy = false }
            do {
                try await session.createPassword(password)
            } catch APIError.server(status: 409, let words) {
                // Somebody has made one meanwhile, in a browser: the sign-in card asks for that
                session.notice = words
                await session.refreshAuth()
            } catch {
                problem = error.localizedDescription
            }
        }
    }
}

/// A forgotten password: a code goes to the owner's recovery address, and with it goes a new one.
struct ForgotPasswordDoor: View {
    @Environment(Session.self) private var session
    var back: () -> Void
    /// What the NAS said to the code that was asked for. The fields for it come with that.
    @State private var asked: ResetAsked?
    @State private var code = ""
    @State private var second = ""
    @State private var wantsSecond = false
    @State private var password = ""
    @State private var again = ""
    @State private var busy = false
    @State private var problem: String?
    @FocusState private var focus: PasswordField?

    var body: some View {
        Door(line: "Reset your password") {
            VStack(alignment: .leading, spacing: 16) {
                if let asked {
                    if let words = asked.words {
                        DoorNote(icon: "envelope", text: words, warns: false).aloud(words)
                    }
                    fields
                } else {
                    Text(Self.about(accounts: session.auth?.accounts == true))
                        .font(.footnote).foregroundStyle(Theme.muted)
                        .fixedSize(horizontal: false, vertical: true)
                }
                if let problem {
                    DoorNote(icon: "exclamationmark.triangle.fill", text: problem).accessibilityIdentifier("problem")
                }
                if asked == nil {
                    DoorButton(title: "Email me a code", busy: busy, action: send)
                        .disabled(busy)
                        .accessibilityIdentifier("sendCode")
                } else {
                    DoorButton(title: "Reset password", busy: busy, action: reset)
                        .disabled(busy || code.isEmpty || password.isEmpty || again.isEmpty || (wantsSecond && second.isEmpty))
                        .accessibilityIdentifier("resetPassword")
                }
                VStack(alignment: .leading, spacing: 4) {
                    Text("No email set up? Reset it on the NAS:")
                    Text(verbatim: "docker compose exec web python -m onenas.reset_password").font(.footnote.monospaced()).textSelection(.enabled)
                }
                .font(.footnote).foregroundStyle(Theme.muted)
                .fixedSize(horizontal: false, vertical: true)
            }
            .card(padding: 20)

            VStack(spacing: 0) {
                // The email is read on this iPhone more often than not, and the app may have been closed
                // meanwhile: a second code would make the first one worthless
                if asked == nil {
                    Button("I have a code already") {
                        problem = nil
                        asked = ResetAsked()
                    }
                    .accessibilityIdentifier("haveCode")
                }
                Button("Back to sign in", action: back).accessibilityIdentifier("backToSignIn")
            }
            .buttonStyle(.doorLink)
        }
        .animation(.snappy(duration: 0.25), value: problem)
        .animation(.snappy(duration: 0.25), value: asked)
        .animation(.snappy(duration: 0.25), value: wantsSecond)
    }

    @ViewBuilder private var fields: some View {
        if session.warnsAboutHTTP { InTheClearNote() }
        DoorField(label: "Code from the email", focused: focus == .code, focus: { focus = .code }) {
            TextField("Code from the email", text: $code, prompt: .standIn("1234 5678"))
                .keyboardType(.numberPad)
                .textContentType(.oneTimeCode)
                .monospacedDigit()
                .focused($focus, equals: .code)
                .accessibilityIdentifier("resetCode")
                .onAppear { focus = .code }
        }
        if wantsSecond {
            DoorField(label: "Code from your authenticator app, or a recovery code", focused: focus == .second, focus: { focus = .second }) {
                TextField("Code from your authenticator app", text: $second, prompt: .standIn("123456"))
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                    .monospacedDigit()
                    .focused($focus, equals: .second)
                    .submitLabel(.next)
                    .onSubmit { focus = .new }
                    .accessibilityIdentifier("resetSecond")
            }
        }
        NewPasswordFields(password: $password, again: $again, focus: $focus, done: reset)
    }

    /// Only the owner's password is reset this way: anyone else would wait for a code that goes to the owner.
    nonisolated static func about(accounts: Bool) -> String {
        "OneNAS emails a code to the recovery address set in Settings → Security. It works once, for 15 minutes."
            + (accounts ? " This is for the owner's password. The owner can set a new one for anyone else." : "")
    }

    private func send() {
        guard !busy else { return }
        problem = nil
        busy = true
        Task {
            defer { busy = false }
            do {
                let said = try await session.askForResetCode()
                wantsSecond = said.needsTwofa == true
                asked = said
            } catch {
                problem = error.localizedDescription
            }
        }
    }

    private func reset() {
        guard !busy else { return }
        problem = NewPassword.trouble(password, again: again)
        guard problem == nil else { return }
        busy = true
        Task {
            defer { busy = false }
            do {
                try await session.resetPassword(code: code, second: wantsSecond ? second.trimmingCharacters(in: .whitespaces) : "", to: password)
                // In, or at the sign-in card, which says that the new password is set
                back()
            } catch APIError.needsCode(let words) {
                // The code from the email was right. That one is still good; this one is used up, or was wrong
                problem = words
                wantsSecond = true
                second = ""
                focus = .second
            } catch {
                problem = error.localizedDescription
            }
        }
    }
}

extension ResetAsked {
    /// Where the code went, in the web app's words. The NAS says the same whether or not there's an
    /// address to send one to, so that nobody learns it by asking.
    var words: String? {
        if let sentTo, !sentTo.isEmpty { return "A code is on its way to \(sentTo). It works for 15 minutes; check spam if it isn't there in a minute." }
        return message
    }
}

/// A new password, typed twice, with what's still wrong with it under the first.
private struct NewPasswordFields: View {
    @Binding var password: String
    @Binding var again: String
    var focus: FocusState<PasswordField?>.Binding
    var done: () -> Void

    var body: some View {
        DoorField(label: "New password", hint: password.isEmpty ? "At least 12 characters" : NewPassword.weak(password) ?? "Looks good",
                  focused: focus.wrappedValue == .new, focus: { focus.wrappedValue = .new }) {
            SecureField("", text: $password)
                .textContentType(.newPassword)
                .focused(focus, equals: .new)
                .submitLabel(.next)
                .onSubmit { focus.wrappedValue = .again }
                .accessibilityIdentifier("newPassword")
        }
        DoorField(label: "Type it again", focused: focus.wrappedValue == .again, focus: { focus.wrappedValue = .again }) {
            SecureField("", text: $again)
                .textContentType(.newPassword)
                .focused(focus, equals: .again)
                .submitLabel(.go)
                .onSubmit(done)
                .accessibilityIdentifier("newPasswordAgain")
        }
    }
}

/// The rules for a password, as the web's page goes by them while it's typed. The NAS has the last
/// word: it also knows a list of common ones, and says so itself.
enum NewPassword {
    /// What's still wrong with it, or nil when it looks good.
    nonisolated static func weak(_ password: String) -> String? {
        let letters = Array(password.unicodeScalars)        // counted as the NAS counts them
        if letters.count < 12 { return Upkeep.count(12 - letters.count, "more character", "more characters") }
        if Set(letters).count < 6 { return "Use more different characters" }
        let kinds: [(Unicode.Scalar) -> Bool] = [{ ("a"..."z").contains($0) }, { ("A"..."Z").contains($0) }, { ("0"..."9").contains($0) }]
        let others = letters.contains { one in !kinds.contains { $0(one) } }
        guard letters.count < 16, kinds.count(where: { letters.contains(where: $0) }) + (others ? 1 : 0) < 3 else { return nil }
        return "Mix upper and lower case, numbers and symbols, or use 16+ characters"
    }

    /// Why it can't be sent yet: it's weak, or not the same twice.
    nonisolated static func trouble(_ password: String, again: String) -> String? {
        weak(password) ?? (password == again ? nil : "The passwords don't match")
    }
}

extension Session {
    /// The first password of a new OneNAS, which also signs in with it.
    func createPassword(_ password: String) async throws {
        try await enter { try await $0.createPassword(password) }
    }

    /// Has a code for a new password emailed.
    func askForResetCode() async throws -> ResetAsked {
        guard let client else { throw APIError.notSignedIn }
        _ = try await Self.within(8) { try await client.health() }
        return try await client.askForResetCode()
    }

    /// A new password in place of a forgotten one, which also signs in with it.
    func resetPassword(code: String, second: String, to password: String) async throws {
        try await enter { try await $0.resetPassword(code: code, second: second, to: password) }
    }

    /// Into the app with the session the NAS opens for whoever sets a password at its door.
    private func enter(_ set: (OneNASClient) async throws -> String) async throws {
        guard let client else { return }
        // A password is for a OneNAS, and not for whatever else may be at the address on this network
        _ = try await Self.within(8) { try await client.health() }
        let token: String
        do {
            token = try await set(client)
        } catch APIError.unreachable(let words) {
            throw APIError.unreachable("\(words) The new password may be set all the same: try to sign in with it.")
        }
        // Meanwhile the person may have gone to type another address: the session is for nobody then
        guard self.client === client, phase == .signIn else {
            let nobodys = OneNASClient(base: client.base, token: token)
            Task.detached { await nobodys.logout() }
            return
        }
        client.token = token
        do {
            // The way a sign-in goes along to another address leads in as well, to the same one
            try await changeAddress(to: address, inTheClear: true)
            guard phase == .signedIn else { throw APIError.notSignedIn }
            notice = nil
            await sessionRenewed()
        } catch {
            // The password is set, and only this way in was closed: it opens the usual one
            self.client?.token = nil
            notice = "Your new password is set. Sign in with it."
            await refreshAuth()
        }
    }
}

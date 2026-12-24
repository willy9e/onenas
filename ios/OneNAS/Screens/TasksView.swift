import SwiftUI

/// What the NAS is doing in the background, and a way to make it wait.
struct TasksView: View {
    @Environment(Session.self) private var session
    @State private var tasks: Loaded<Tasks> = .waiting
    @State private var problem: String?

    var body: some View {
        LoadedView(state: tasks, retry: load) { t in
            CardList {
                Section {
                    if t.control.paused {
                        Label("Background work is paused", systemImage: "pause.circle").foregroundStyle(.orange)
                        Button("Carry on now") { change { try await $0.taskControl(["pause": 0]) } }
                    } else {
                        Menu("Pause background work") {
                            Button("For an hour") { change { try await $0.taskControl(["pause": 60]) } }
                            Button("Until the morning") { change { try await $0.taskControl(["pause": "morning"]) } }
                            Button("Until I say") { change { try await $0.taskControl(["pause": "on"]) } }
                        }
                    }
                    Toggle("Only work at night", isOn: Binding(get: { t.control.nightAll }, set: { on in
                        change { try await $0.taskControl(["night_all": .b(on)]) }
                    }))
                    Button("Look for new files now") { change { try await $0.scanNow() } }
                } footer: {
                    if let cpu = t.cpu {
                        Text("The NAS is using \(Int(cpu.rounded()))% of its processor" + (t.mem.flatMap { m in t.memTotal.map { " and \(Words.size(m) ?? "") of \(Words.size($0) ?? "") memory" } } ?? "") + ".")
                    } else if !t.workerOk {
                        Text("The NAS's background worker isn't running.")
                    }
                }

                let busy = t.tasks.filter { $0.state != "idle" }
                if !busy.isEmpty {
                    Section("Now") { ForEach(busy) { TaskLine(task: $0) } }
                }
                Section("Everything it does") {
                    ForEach(t.tasks.filter { $0.state == "idle" }) { TaskLine(task: $0) }
                }
            }
            .refreshable { await load() }
        }
        .navigationTitle("Tasks")
        .problem($problem)
        .task {
            while !Task.isCancelled {
                await load()
                try? await Task.sleep(for: .seconds(5))
            }
        }
    }

    private func change(_ work: @escaping (OneNASClient) async throws -> Void) {
        Task {
            problem = await session.attempt(work)
            await load()
        }
    }

    private func load() async {
        await session.load($tasks) { try await $0.tasks() }
    }
}

private struct TaskLine: View {
    var task: TaskRow

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack {
                Text(task.name)
                Spacer()
                if task.state != "idle" {
                    Text(task.state.capitalized).font(.caption).foregroundStyle(task.state == "running" ? Theme.shared.accent : .orange)
                }
            }
            Text(task.detail.isEmpty ? (task.why.isEmpty ? task.what : task.why) : task.detail)
                .font(.footnote).foregroundStyle(.secondary)
            if let p = task.progress, p.count == 2, p[1] > 0 {
                ProgressView(value: Double(min(p[0], p[1])), total: Double(p[1]))
            } else if let left = task.left, left > 0 {
                Text("\(left) to go").font(.footnote).foregroundStyle(.secondary)
            }
        }
        .accessibilityElement(children: .combine)
    }
}

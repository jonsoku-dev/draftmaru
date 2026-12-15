import SwiftUI

@main struct BookingReview: App {
    var body: some Scene {
        WindowGroup {
            Booking()
                .dynamicTypeSize(CommandLine.arguments.contains("-large") ? .accessibility1 : .large)
        }
    }
}

struct Booking: View {
    @State private var confirmed = 2
    @State private var nights = 2
    @State private var editing = false
    private let arguments = CommandLine.arguments

    var body: some View {
        let discount = nights >= 2 || arguments.contains("-price") ? 20000 : 0
        let total = (160000 * nights - discount).formatted(.number.locale(Locale(identifier: "ko_KR")))
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                Text("서울 · 북촌").foregroundStyle(.teal)
                Text("안뜰 한옥").font(.title.bold())
                Text(editing ? "날짜 선택 중" : "예약 확정")
                Text("3월 8일 – 3월 \(8 + nights)일 · \(nights)박")
                Divider()
                Text("1박 160,000원")
                Text(nights >= 2 ? "연박 할인  −20,000원" : "연박 할인 없음")
                Text("총액")
                Text("\(total)원").font(.title.bold()).lineLimit(1)
                    .frame(width: arguments.contains("-clip") ? 88 : nil)
                    .accessibilityIdentifier("total")
                if editing {
                    Picker("숙박 일수", selection: $nights) {
                        Text("1박").tag(1)
                        Text("2박").tag(2)
                    }.pickerStyle(.segmented)
                    Button("확정") { confirmed = nights; editing = false }.buttonStyle(.borderedProminent)
                    Button("취소") { nights = confirmed; editing = false }.buttonStyle(.bordered)
                } else {
                    Button("날짜 변경") { editing = true }.buttonStyle(.borderedProminent)
                }
            }.frame(maxWidth: .infinity, alignment: .leading).padding(24)
        }.background(Color(red: 0.973, green: 0.965, blue: 0.937))
         .tint(Color(red: 0.086, green: 0.361, blue: 0.314)).preferredColorScheme(.light)
    }
}

import XCTest

final class BookingTests: XCTestCase {
    func testLarge() throws { try play(["-large"]) }
    func testPrice() throws { try play(["-large", "-price"]) }
    func testClip() throws { try play(["-large", "-clip"]) }
    func testDefault() throws { try play([]) }

    private func play(_ arguments: [String]) throws {
        continueAfterFailure = false
        let app = XCUIApplication()
        app.launchArguments = arguments
        app.launch()
        for (index, action) in ["", "날짜 변경", "1박", "확정", "날짜 변경", "2박", "취소"].enumerated() {
            if !action.isEmpty {
                let button = app.buttons[action]
                XCTAssertTrue(button.waitForExistence(timeout: 6))
                if !button.isHittable { app.swipeUp() }
                button.tap()
            }
            let total = app.staticTexts["total"]
            XCTAssertTrue(total.waitForExistence(timeout: 5))
            if !total.isHittable { app.swipeDown() }
            let frame = total.frame
            let texts = app.staticTexts.allElementsBoundByIndex.map(\.label)
            let observation: [String: Any] = [
                "state": try XCTUnwrap(texts.first { ["날짜 선택 중", "예약 확정"].contains($0) }),
                "dates": try XCTUnwrap(texts.first { $0.hasPrefix("3월 ") }),
                "amount": total.label,
                "bounds": [frame.minX, frame.minY, frame.maxX, frame.maxY],
                "visible": total.isHittable && frame.width >= 3 * frame.height && app.frame.contains(frame)
            ]
            let data = try JSONSerialization.data(withJSONObject: observation)
            for (name, item) in [
                ("reading", XCTAttachment(data: data, uniformTypeIdentifier: "public.json")),
                ("screen", XCTAttachment(data: app.screenshot().pngRepresentation, uniformTypeIdentifier: "public.png"))
            ] {
                item.name = "booking-\(index)-\(name)"
                item.lifetime = .keepAlways
                add(item)
            }
        }
    }
}

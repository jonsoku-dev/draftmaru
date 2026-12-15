package org.draftmaru.bookingreview

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import java.text.NumberFormat
import java.util.Locale

class Booking : ComponentActivity() {
    override fun onCreate(state: Bundle?) {
        super.onCreate(state)
        val fault = intent.getStringExtra("fault")
        val large = intent.getBooleanExtra("large", false)
        setContent {
            val density = LocalDensity.current
            CompositionLocalProvider(LocalDensity provides Density(density.density, if (large) 1.4f else density.fontScale)) {
                MaterialTheme(colorScheme = lightColorScheme(primary = Color(0xFF165C50))) {
                    BookingForm(fault)
                }
            }
        }
    }
}

@Composable
private fun BookingForm(fault: String?) {
    var confirmed by remember { mutableIntStateOf(2) }
    var nights by remember { mutableIntStateOf(2) }
    var editing by remember { mutableStateOf(false) }
    val discount = if (nights >= 2 || fault == "price") 20000 else 0
    val amount = NumberFormat.getIntegerInstance(Locale.KOREA).format(160000 * nights - discount)
    Surface(Modifier.fillMaxSize(), color = Color(0xFFF8F6EF)) {
        Column(Modifier.safeDrawingPadding().verticalScroll(rememberScrollState()).padding(24.dp),
            verticalArrangement = Arrangement.spacedBy(16.dp)) {
            Text("서울  ·  북촌", color = MaterialTheme.colorScheme.primary)
            Text("안뜰 한옥", fontSize = 28.sp, fontWeight = FontWeight.Bold)
            Text(if (editing) "날짜 선택 중" else "예약 확정")
            Text("3월 8일 – 3월 ${8 + nights}일 · ${nights}박")
            HorizontalDivider()
            Text("1박 160,000원")
            Text(if (nights >= 2) "연박 할인  −20,000원" else "연박 할인 없음")
            Text("총액")
            Text("${amount}원", if (fault == "clip") Modifier.width(88.dp) else Modifier.fillMaxWidth(),
                 fontSize = 28.sp, fontWeight = FontWeight.Bold, maxLines = 1)
            if (editing) {
                Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                    for (count in 1..2) {
                        FilterChip(selected = nights == count, onClick = { nights = count }, label = { Text("${count}박") })
                    }
                }
                Button(onClick = { confirmed = nights; editing = false }, modifier = Modifier.fillMaxWidth()) { Text("확정") }
                OutlinedButton(onClick = { nights = confirmed; editing = false }, modifier = Modifier.fillMaxWidth()) { Text("취소") }
            } else {
                Button(onClick = { editing = true }, modifier = Modifier.fillMaxWidth()) { Text("날짜 변경") }
            }
        }
    }
}

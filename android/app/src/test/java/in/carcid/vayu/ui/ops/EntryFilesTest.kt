package `in`.carcid.vayu.ui.ops

import `in`.carcid.vayu.core.forms.Field
import org.junit.Assert.assertEquals
import org.junit.Test

class EntryFilesTest {
    private fun field(type: String) = Field("k", "K", type, "", false, null, null, true, "edit", mapOf("max_count" to 3))

    @Test fun aFileGoesIntoItsAnswerAndAnArrivedOneTakesItsPlace() {
        val photo = field("photo")
        val v = withFile(photo, listOf("m1"), "${LOCAL}x")
        assertEquals(listOf("m1", "${LOCAL}x"), v)
        assertEquals(listOf("m1", "m2"), swapFile(v, "${LOCAL}x", "m2"))
        assertEquals(listOf("m1"), withoutFile(photo, v, "${LOCAL}x"))
        assertEquals(null, withoutFile(photo, listOf("m1"), "m1"))
        val sign = field("signature")
        assertEquals("s2", withFile(sign, "s1", "s2"))                    // one signature: the new one replaces it
        assertEquals("s2", swapFile("${LOCAL}y", "${LOCAL}y", "s2"))
        assertEquals(null, withoutFile(sign, "s2", "s2"))
    }

    @Test fun filesOnTheirWayNeverReachTheServer() {
        val answers = mapOf("name" to "${LOCAL}not a file", "photos" to listOf("m1", "${LOCAL}x"), "sign" to "${LOCAL}y", "docs" to listOf("${LOCAL}z"))
        assertEquals(mapOf("name" to "${LOCAL}not a file", "photos" to listOf("m1")), arrivedOnly(answers, setOf("photos", "sign", "docs")))
    }

    @Test fun aClearedAnswerIsSentEmptySoTheServerClearsIt() {          // the server keeps any answer not sent
        val sent = toSend(mapOf("name" to "", "amount" to 5.0, "photos" to null), had = setOf("name", "photos", "sign", "amount"))
        assertEquals(mapOf("amount" to 5.0, "name" to null, "photos" to null, "sign" to null), sent)
        assertEquals(mapOf("name" to "Asha"), toSend(mapOf("name" to "Asha"), had = emptySet()))   // a new entry: nothing to clear
    }
}

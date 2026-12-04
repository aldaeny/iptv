package app.drivelink.receiver

import app.drivelink.receiver.security.TrustedSenderStore
import org.junit.Assert.*
import org.junit.Test

/**
 * #28: the always-trust flag — not mere store membership — decides auto-approval.
 * Malformed entries must degrade to one-time approval (fail-safe), never to
 * auto-approve, because the receiver builds "name|epochMs|flag" strings.
 */
class TrustedSenderStoreFlagTest {
    @Test fun storedFlagOneMeansAlwaysTrust() {
        assertTrue(TrustedSenderStore.parseAlwaysTrustFlag("My Car|1700000000000|1"))
    }

    @Test fun storedFlagZeroMeansOneTimeApprovalOnly() {
        assertFalse(TrustedSenderStore.parseAlwaysTrustFlag("My Car|1700000000000|0"))
    }

    @Test fun absentOrNullEntryNeverAutoApproves() {
        assertFalse(TrustedSenderStore.parseAlwaysTrustFlag(null))
        assertFalse(TrustedSenderStore.parseAlwaysTrustFlag(""))
    }

    @Test fun entryMissingFlagFieldNeverAutoApproves() {
        assertFalse(TrustedSenderStore.parseAlwaysTrustFlag("My Car"))
        assertFalse(TrustedSenderStore.parseAlwaysTrustFlag("My Car|1700000000000"))
    }

    @Test fun malformedFlagValueNeverAutoApproves() {
        assertFalse(TrustedSenderStore.parseAlwaysTrustFlag("My Car|1700000000000|yes"))
        assertFalse(TrustedSenderStore.parseAlwaysTrustFlag("My Car|1700000000000|2"))
        // A display name containing '|' shifts the fields — flag parsing must
        // fail safe (one-time) rather than misread a timestamp as "1".
        assertFalse(TrustedSenderStore.parseAlwaysTrustFlag("A|B|1700000000000"))
    }
}

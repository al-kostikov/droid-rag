package com.example.app

import android.util.Log
import com.example.app.model.User
import com.example.app.network.ApiService

/**
 * Repository for managing user data.
 * Handles both local cache and remote API calls.
 */
class UserRepository(
    private val apiService: ApiService,
    private val userDao: UserDao
) {
    suspend fun getUser(userId: String): User? {
        val cached = userDao.findById(userId)
        if (cached != null) {
            Log.d(TAG, "Returning cached user: $userId")
            return cached
        }

        return try {
            val user = apiService.fetchUser(userId)
            userDao.insert(user)
            user
        } catch (e: Exception) {
            Log.e(TAG, "Failed to fetch user: $userId", e)
            null
        }
    }

    suspend fun getAllUsers(): List<User> {
        return userDao.getAll()
    }

    suspend fun deleteUser(userId: String) {
        userDao.deleteById(userId)
    }

    companion object {
        private const val TAG = "UserRepository"
    }
}

interface UserDao {
    suspend fun findById(id: String): User?
    suspend fun getAll(): List<User>
    suspend fun insert(user: User)
    suspend fun deleteById(id: String)
}

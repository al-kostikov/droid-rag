package com.example.app

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.example.app.model.User
import kotlinx.coroutines.launch

class MainViewModel(
    private val userRepository: UserRepository
) : ViewModel() {

    private var cachedUsers: List<User> = emptyList()

    suspend fun loadUsers(): List<User> {
        cachedUsers = userRepository.getAllUsers()
        return cachedUsers
    }

    fun refreshData() {
        viewModelScope.launch {
            cachedUsers = userRepository.getAllUsers()
        }
    }

    fun getUserCount(): Int = cachedUsers.size
}
